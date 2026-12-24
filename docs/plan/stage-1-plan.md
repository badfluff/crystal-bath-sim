# Stage 1 implementation plan: core interfaces, models and solvers

*Draft 1, 21 Dec 2026. **Status: implemented 23 Dec 2026 (PRs 1–6); all decisions S1-D1 to S1-D5 approved as recommended.** As-built notes: built-in parameter sets live in `src/bathsim/models/paramsets/`; `linearize(x_op, p)` follows the model guide (no `env`); evaporation uses the net form `k_evap·(p_sat(T_water) − rh_surround·p_sat(T_amb))` from the updated model guide, so the decay test runs with default parameters. This plan is written for whoever implements it, human or AI agent. Read it together with:*
1. *[Roadmap draft 2](crystal-bath-simulator-roadmap.md), §4 (interfaces) and §5 (public API).*
2. *[Model implementation guide](../models/model-implementation-guide.md): equations, parameter tables and required tests for every model. **It is the spec for the models.** This plan doesn't repeat its tables.*
3. *Background: [model A](../models/model-A-theoretical.md), [model B](../models/model-B-data-driven.md), [rough constants](../models/model-B-rough-constants.md), [tote-air study](../models/tote-air-effect.md), [test plan](../experiments/test-plan.md).*

**Precedence when documents disagree:** this plan > roadmap §4–§5 > model implementation guide > background docs. That's for interfaces only. For model equations and numbers, the guide always wins.

Items tagged **[S1-Dn]** are decisions for Tommy. Each one has a recommendation, and the plan assumes it unless Tommy says otherwise.

---

## 1. Goal and scope

**Goal:** a headless, tested core that can take any registered model, with any compatible solver, and run it open loop from a heater-power input over time. The physics must be validated against analytic solutions, a reference solver and real data.

**In scope**

| Area | What |
|---|---|
| Parameters | `param()` metadata helper, `Params` validation, parameter-set TOML files (`configs/models/<model>__<set>.toml`) |
| Registry | Generic registry with name, description and metadata. Built-in models and solvers register on import |
| Model interfaces | `Model`, `ContinuousModel`, `DiscreteModel` protocols; `Env`; `InitialConditions` (rest / steady / explicit); optional capabilities `linearize`, `hold_power` |
| Solvers | `euler`, `rk4` (fixed step, lands exactly on segment ends), `scipy` (`solve_ivp` per segment, the reference) |
| Run machinery | `Stepper` (model + solver, or discrete model alone), the **input delay line** (`input_delay_s` FIFO), piecewise-constant inputs, and an open-loop runner that returns a `Trajectory` |
| Models | `theoretical_1node`, `theoretical_3node`, `theoretical_4node`, `empirical_fopdt`, `empirical_sopdt` (guide order-of-work steps 1–3) |
| Data | Minimal `load_log()` + 1 s resampling, just enough for the session 5 and session 4 golden tests |
| Deliverables | Open-loop demo script + figure, benchmark script with baseline timings, `docs/numerics.md`, `docs/architecture.md` |

**Out of scope here (later stages):** controllers, actuators, sensor model, `Scenario`/`simulate()`/`Session` (Stage 2). Profiles beyond "constant" and "piecewise constant" (Stage 3). `fit()`, `empirical_sopdt_tote`, `empirical_arx`, and the measured-tote-air model (Stage 4). Numba and exact discretization (Stage 5).

> **[S1-D1] Include the two empirical models, the delay line and a minimal log loader in Stage 1?** The roadmap had Stage 1 as physics only. **Recommendation: yes.** The session 5 golden test is the only check of the core against *real* data, it exercises the delay line, and it's cheap. I've confirmed it's achievable: a throwaway RK4 replay at dt = 1 s gives RMS 0.0275 °C, max 0.094 °C and a 54.84 °C peak, all inside the guide's limits (≤ 0.03, ≤ 0.15, within 0.1 of 54.88).

---

## 2. Design details

### 2.1 Parameters (`bathsim/core/params.py`)

Parameters are **frozen dataclasses**. Each field carries metadata through a helper, so the GUI can build sliders later with no extra work:

```python
def param(default, *, unit: str, min: float, max: float, doc: str,
          log: bool = False, source: str = "") -> dataclasses.Field: ...
def option(default: str, *, choices: tuple[str, ...], doc: str) -> dataclasses.Field: ...

@dataclass(frozen=True)
class Theoretical4NodeParams(ParamsBase):
    C_plate_J_per_K: float = param(500, unit="J/K", min=100, max=2000,
                                   doc="Plate top + element", source="first principles, model-A §4")
    radiation: str = option("lumped", choices=("lumped", "explicit"), doc="...")
    ...
    @property
    def C_water_J_per_K(self) -> float: ...   # derived values are properties, not fields
```

`ParamsBase` provides:
- `describe() -> list[ParamInfo]`: name, value, unit, min, max, log flag, doc, source.
- `validate() -> list[Issue]`: out-of-range values; any `R_`, `C_`, `tau` or time constant ≤ 0; `theta_s` > 600 s (guide §1.4).
- `replace(**changes)`: a validated copy.
- `to_dict()` / `from_dict()`. Unknown keys are an **error**, not silently ignored.

**Parameter sets** (`bathsim/core/paramsets.py`). TOML layout:

```toml
[meta]
model = "empirical_sopdt"
set = "session5_2026-12-21"
source = "fit session_5, see docs/models/model-B-rough-constants.md"
created = 2026-12-21

[params]
K_K_per_W = 1.278
tau1_s = 167.3
...
```

API: `load_param_set(path) -> ParamSet`, `save_param_set(ps, path)`, `list_param_sets(model)`, `default_param_set(model)`. A `ParamSet` holds `model`, `name`, `meta`, `params`. Missing keys take the dataclass default; the loader records which keys came from the file.

Stage 1 ships: `theoretical_1node__default.toml`, `theoretical_3node__first_principles.toml`, `theoretical_4node__first_principles.toml`, `empirical_fopdt__session5_2026-12-21.toml`, `empirical_sopdt__session5_2026-12-21.toml`.

> **[S1-D2] TOML writing.** Python's standard library reads TOML but can't write it. **Recommendation:** add the tiny `tomli-w` dependency rather than hand-writing a TOML writer.

### 2.2 Registry (`bathsim/core/registry.py`)

```python
class Registry(Generic[T]):
    def register(self, name: str, obj: T, *, description: str, **meta) -> None
    def get(self, name: str) -> T          # KeyError lists the available names
    def list(self) -> list[RegistryEntry]  # name, description, meta
MODELS: Registry[type[Model]]
SOLVERS: Registry[type[Solver]]

@register_model("theoretical_4node", description="Default physics model: ...")
class Theoretical4Node(ContinuousModel): ...
```

Registering a name twice is an error. `bathsim.models` and `bathsim.solvers` import their modules in `__init__.py`, so importing the package registers the built-ins. Discovering user files from `models/` and `controllers/` folders, and hot reload, wait for Stage 2.

`theoretical_3node` is its own registry entry with its own default parameter set, even if it shares code with the 4-node model (guide §1.7).

### 2.3 Model interfaces (`bathsim/core/model.py`)

Follows roadmap §4.2 and guide §1, with these concrete choices:

- **State** is a 1-D `numpy.float64` array. Its order is fixed by `state_names`. Models unpack it into plain floats inside `derivatives` and return `np.array([...])`. That's plain-float arithmetic, so Stage 5's Numba version is a copy, not a rewrite (guide §1.6).
- **`Env`** is a frozen dataclass: `T_room: float`, `stirrer_on: bool = True`, `signals: Mapping[str, float] = {}`. `signals` is the extension point for measured disturbances such as `T_tote_measured`, which the tote-air study's recommended model will need in Stage 4. A model may read only the env fields it declares in `env_inputs: tuple[str, ...]`. The runner checks that they're present.
- **Input** is `u_heater_W: float`, already delayed by the run loop when `input_delay_s > 0`. Models never implement a delay (guide §5).
- **`input_delay_s`** is a property computed from params (for example, `theta_s`). The default is 0.
- **Capabilities** are discovered by `capabilities(model) -> frozenset[str]` from the methods it defines: `"linearize"`, `"hold_power"`, later `"numba"`.
- **`InitialConditions`** is a dataclass: `mode: Literal["rest", "steady", "explicit"]`, `T_room`, `T_probe: float | None`, `states: dict[str, float] | None`, `u_before_start_W: float | None`. When `u_before_start_W` is `None` it is filled in automatically: 0 W for `rest`, `hold_power(...)` for `steady`, and 0 W for `explicit` (with a warning if `input_delay_s > 0`). `initial_state(params, init)` returns the state; a separate `resolve_initial(model, params, init) -> (x0, u_before_W)` does the filling in.

```python
class ContinuousModel(ABC):
    name: ClassVar[str]
    Params: ClassVar[type[ParamsBase]]
    state_names: ClassVar[tuple[str, ...]]
    env_inputs: ClassVar[tuple[str, ...]] = ("T_room",)
    def input_delay_s(self, p) -> float: return 0.0
    @abstractmethod
    def derivatives(self, t: float, x: np.ndarray, u_heater_W: float, env: Env, p) -> np.ndarray
    @abstractmethod
    def outputs(self, x: np.ndarray, env: Env, p) -> dict[str, float]   # must contain "T_probe"
    @abstractmethod
    def initial_state(self, p, init: InitialConditions) -> np.ndarray
    # optional:
    def linearize(self, x_op, env, p) -> tuple[A, B, C, D]
    def hold_power(self, T_probe: float, T_room: float, p) -> float
```

Note: `outputs` takes `env` (roadmap §4.2 didn't), because the empirical models compute `T_probe = env.T_room + x2`. I'll update the roadmap to match.

`DiscreteModel` has the same shape, with `native_dt` and `step(x, u, env, dt, p)` in place of `derivatives`. No discrete model ships in Stage 1, but the interface and the `Stepper` path for it are built and tested with a small test-only discrete model.

### 2.4 Solvers (`bathsim/solvers/`)

```python
class Solver(ABC):
    name: ClassVar[str]
    requires: ClassVar[frozenset[str]] = frozenset()
    def advance(self, model, p, x: np.ndarray, u_W: float, env: Env,
                t0: float, t1: float) -> np.ndarray
```

- **Input and env are held constant over one `advance` call.** The runner splits time at every change, so solvers never see a discontinuity.
- `euler(max_step=1.0)` and `rk4(max_step=1.0)` split `[t0, t1]` into `n = ceil((t1 − t0)/max_step)` *equal* substeps, so they land exactly on `t1`.
- `scipy(method="LSODA", rtol=1e-9, atol=1e-9)` calls `solve_ivp` once per segment. It's slow but accurate: the reference solution in tests, not for routine use.
- `make_stepper(model, p, solver)` checks that `solver.requires` is a subset of the model's capabilities. For a `DiscreteModel` it ignores the solver and checks that segment lengths are multiples of `native_dt`.

> **[S1-D3] Default `max_step`.** **Recommendation: 1.0 s for RK4.** With the fastest time constant at about 10 s (the probe), RK4 is stable up to about 28 s and accurate to well under 1e-4 °C at 1 s. The convergence test (§3) checks this, and the benchmark records the speed cost of 0.25 s.

### 2.5 Delay line and open-loop runner (`bathsim/core/timeline.py`, `bathsim/core/openloop.py`)

Inputs are **piecewise-constant signals**: `PiecewiseConstant(times, values)`, where `values[i]` holds on `[times[i], times[i+1])`.

`DelayLine(delay_s, u_before_W)`:
- `push(t, u)` records "the command changed to u at time t".
- `value_at(t)` returns the command in force at `t − delay_s`, or `u_before_W` if `t − delay_s` is before the first command.
- `breakpoints(t0, t1)` returns the times inside `(t0, t1)` where the *delayed* signal changes, that is, earlier push times plus the delay.

Stage 2's closed loop uses the same `DelayLine`, with the controller pushing commands as it runs. It's built here so the delay contract is tested once.

`run_open_loop(model, params, solver, init, u_W, env, t_end, record_dt=1.0) -> Trajectory`:
1. `x0, u_before = resolve_initial(...)`.
2. Build the segment boundaries: every `u_W` change shifted by the delay, every `env` change, and every record time.
3. For each segment, `x = stepper.advance(x, u_delayed, env, t_a, t_b)`. At each record time, store the state, `model.outputs()`, the commanded input and the delayed input.
4. Return a `Trajectory`: `t`, `states: dict[name, array]`, `outputs: dict[name, array]`, `u_cmd_W`, `u_applied_W`, and `meta` (model name, param-set name, solver name and options, init, wall-clock time).

`env` in Stage 1 is an `Env` or a `PiecewiseConstant`-style callable that returns an `Env` with breakpoints. Continuous ambient profiles arrive in Stage 3; the runner samples them at segment starts.

> **[S1-D4] Holding `env` constant within a segment.** Room temperature changes over hours and segments are about 1 s, so the error is negligible. It keeps solvers simple and model-agnostic. **Recommendation: accept.**

`Trajectory` gets `to_csv()` and a `plot()` helper in `bathsim/plotting.py`. The plotting helper imports matplotlib lazily, so `core` never depends on it (roadmap principle 1).

### 2.6 Minimal log loading (`bathsim/data/logs.py`)

`load_log(path) -> MeasuredRun` with `t_s` (seconds from the first row), `T_C`, `target_C`, `duty` (or `None`), `extras: dict[str, array]`, `source_path`.
- Handles every format in `data/logs/`: `heatingPower` or `heating_power`; ISO timestamps with or without `Z`; files with no power column (`duty=None`).
- Uses the standard `csv` module + NumPy. **No pandas dependency in the core.**
- `resample(run, dt=1.0)`: temperature by linear interpolation, duty by previous-value hold (guide §3.2). That's the preprocessing the golden tests need.
- Fuller handling (session metadata, modes, validation flags) waits for Stage 4.

### 2.7 Public API additions (`bathsim/api.py`)

Stage 1 exposes only what exists: `list_models()`, `list_solvers()`, `list_param_sets(model)`, `load_param_set(path)`, `describe(params)`, `run_open_loop(...)`, `load_log(path)`. `Scenario`, `simulate()` and `Session` arrive in Stage 2.

---

## 3. Tests

All tests run with `uv run pytest`. Tests that take more than about 5 s are marked `@pytest.mark.slow`. CI runs everything.

**Core**
- `param()` metadata round trip; `validate()` catches out-of-range values, non-positive values and `theta_s` > 600.
- Parameter-set TOML round trip; an unknown key raises; every shipped set loads and validates.
- Registry: duplicate names raise; an unknown name's error lists the available names; all seven guide names are present once Stage 4 is done (Stage 1 checks its five).
- `PiecewiseConstant` and `DelayLine`: values, breakpoints, `u_before_W` before the first command, and zero delay as a pass-through.
- `InitialConditions`: all three modes for every model that supports them; `explicit` with a missing name raises.

**Solvers** (on `theoretical_1node`, which has an exact solution)
- RK4 at dt = 1 s matches the analytic solution to 1e-6 °C over 10 h; Euler to 0.01 °C (guide §2.3).
- **Convergence order:** halving dt cuts the error by about 2× for Euler and about 16× for RK4 (accept 1.8–2.2× and 14–18×).
- Results land exactly on segment ends; a segment shorter than `max_step` works.
- A test-only `DiscreteModel` steps correctly; a mismatched dt raises.

**Models** (every test the guide lists, with its tolerances)
- `theoretical_4node`: tests 1–5 from guide §2.1 (energy conservation, decay to room, steady state from `hold_power`, linearization vs. `expm`, order of magnitude vs. data).
- `theoretical_3node`: adapted tests 1–4, plus the tote-limit match against 4-node.
- `empirical_fopdt`: exact step response including zero output before θ. This also tests the delay line end to end.
- `empirical_sopdt`: **golden test on session 5** (RMS ≤ 0.03, max ≤ 0.15, peak within 0.1 °C of 54.88) and the session 4 test (RMS ≤ 0.035).
- `hold_power` agrees with a long simulation to 0.01 W, for every model that has it.

**Cross-cutting**
- **Swap test:** every registered solver runs every compatible registered model on a 2-hour standard input (20 min at 180 W, then 25 W). Solvers agree with `scipy` to 1e-3 °C (RK4) or 0.05 °C (Euler).
- **RK4 vs. scipy** on `theoretical_4node` with explicit radiation and evaporation turned on (the nonlinear case), to 1e-4 °C.

**Verified before writing this plan** (throwaway scripts, not in the repo):
- With guide defaults, 4-node time constants are 10 s, 162 s, 14.5 min and 2.3 h; the 12-minute heating rate is 1.82 °C/min; total conductance is 0.66 W/K. All match the guide's reference values for test 5.
- The session 5 golden replay passes with margin on max error and peak, but **the RMS margin is thin** (0.0275 vs. ≤ 0.03). The loader must resample exactly as the guide says: time zero at the first row, 1 s grid, duty zero-order hold, delay applied on that grid.

---

## 4. Deliverables

| File | Content |
|---|---|
| `scripts/open_loop_demo.py` | Runs `theoretical_4node`, `theoretical_1node` and `empirical_sopdt` on the standard input (20 min at 180 W, then off for 3 h). Plots every state and `T_probe` from all three models on one figure → `docs/figures/stage1_open_loop.png` |
| `scripts/benchmark.py` | Wall-clock time for 2 h and 72 h open-loop runs, per model and solver, at max_step 0.25 and 1.0 s. Results go into `docs/numerics.md` as the **Stage 5 baseline** |
| `docs/architecture.md` | Blocks, interfaces and data flow as built (a living version of roadmap §4) |
| `docs/numerics.md` | How Euler, RK4 and `solve_ivp` work; why time is split at input changes; stability vs. accuracy; what each validation test proves; the convergence plot; benchmark table |
| `docs/models/*.md` (short pages) | One page per implemented model: "What it represents" plus the parameter table, generated from the guide (guide §6 step 7) |
| Roadmap update | `outputs(x, env, p)` signature, `Env.signals`, `env_inputs` |

Expected performance in plain Python (not a requirement yet): about 20–60 µs per RK4 step for the 4-node model, so a 2-hour run at max_step 1 s takes roughly 0.2–0.5 s. Numba in Stage 5 is where this becomes fast enough for interactive sliders.

---

## 5. Work order (milestones)

Each milestone is a small, reviewable unit with its tests passing.

| # | Milestone | Contents |
|---|---|---|
| M1 | Parameters + registry | `params.py`, `paramsets.py`, `registry.py`, `Issue` type, tests |
| M2 | Model interface + first model | `model.py` (`Env`, `InitialConditions`, ABCs, capabilities), `theoretical_1node` + parameter set |
| M3 | Solvers + runner | `euler`, `rk4`, `scipy`, `Stepper`, `PiecewiseConstant`, `DelayLine`, `run_open_loop`, `Trajectory`; exact-solution and convergence tests |
| M4 | Empirical models + data | `empirical_fopdt`, `empirical_sopdt`, parameter sets, `load_log` + `resample`, golden tests |
| M5 | Physics models | `theoretical_4node`, `theoretical_3node`, parameter sets, guide tests 1–5 + tote limit |
| M6 | Cross-checks + docs | Swap test, `api.py` additions, demo and benchmark scripts, `docs/numerics.md`, `docs/architecture.md`, model pages, roadmap update |

> **[S1-D5] How do you want to review?** **Recommendation:** one pull request per milestone (6 PRs), each with tests and a short explanation, so you can follow along and learn from each piece. The alternative is one PR for all of Stage 1, which is faster but much harder to review.

---

## 6. Open questions for Tommy

| # | Question | Recommendation |
|---|---|---|
| S1-D1 | Include the empirical models, delay line and minimal loader in Stage 1? | Yes |
| S1-D2 | Add `tomli-w` for writing TOML? | Yes |
| S1-D3 | Default RK4 `max_step`? | 1.0 s |
| S1-D4 | Hold `env` constant within a segment? | Yes |
| S1-D5 | One PR per milestone? | Yes |
| — | The tote-air study recommends a second sensor in the tote air and a model that takes it as an input (`empirical_sopdt_measured_tote`). It isn't in the implementation guide yet, and the models thread is waiting for your go-ahead. Stage 1 doesn't depend on it, but `Env.signals` is designed so it slots in later | Agree with the direction (it's for the models thread to finalize) |
