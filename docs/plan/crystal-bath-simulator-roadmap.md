# Crystal Bath Simulator: Plan and Roadmap

*Draft 2.2, 24 Dec 2026 (draft 2.1: 23 Dec, draft 2: 21 Dec). Draft 1 is kept at `docs/plan/crystal-bath-simulator-roadmap-draft1.md`.*
*Items tagged **[D-x.y]** are still open for Tommy. Items tagged **[Decided]** are settled.*

**What changed in draft 2.2** (24 Dec)
- **`Session` moves from Stage 7 to Stage 3** (Tommy's decision), so the backend is ready for a front end before any GUI work starts.
- **New Stage 3b: C++ engine.** Once Stage 3 is done, the calculation core is rewritten in C++ and checked against the Python version.
- **New Stage 3c: tuning window.** A small PySide6 window with live sliders comes right after the engine.
- Stages 5, 6, 7 and 8 shrink or change as a result. Each has an addendum.

**What changed in draft 2.1** (Tommy's decision, 23 Dec)
- New §3a, **modeling philosophy**: the goal is a robust controller, not a perfect simulator. The physics model's parameters are treated as **ranges**, and controllers are tuned against a **family of models** that all agree with the measured data.
- **Stage 4 is lighter:** measure the easy quantities, fit only what the data can identify, then stop.
- **Stage 5 gains a model-ensemble tool** (sample, filter against logs, run controllers across the family), replacing the loose "±20 % robustness runs".
- **Stage 6 scores controllers on their worst ensemble member.**
- Stage 1 is done (PRs 1–6), so the loader and data-driven models listed under Stage 4 already exist.

**What changed since draft 1**
- Recorded your answers to O1–O4 and the clarifying questions (§1).
- Added what I learned from the `Rotary-Crystalizer` firmware and data (§2).
- Plant **models** are now swappable, like controllers, and **solvers** are swappable too, independently of the model (§4).
- The two starting models (theoretical and data-driven) are specified in their own documents, written in the models thread (§3).
- New section: the backend's **public API**, i.e. what the front end is allowed to call (§5).
- New section: how to model **heater input**, averaged power vs. on/off edges (§6).
- Roadmap stages updated (§8). Documentation and write-ups are now a deliverable of every stage.

---

## 1. Settled decisions

| # | Decision | Answer |
|---|---|---|
| O1 | Solver path | **[Decided]** Plain Python RK4 first, validated against SciPy, then faster methods later. Solvers must be swappable (§4). *Draft 2.2: the faster method is a C++ engine (Stage 3b).* |
| O2 | GUI | **[Decided]** PySide6, with pyqtgraph for plots. |
| O3 | Firmware | **[Decided]** Arduino C++ stays. Controllers are written in Python for the simulator and translated to C++ by hand. *Draft 2.2: from Stage 3b, controllers can also be written in C++ and shared with the firmware.* |
| O4 | Tooling | **[Decided]** uv + TOML + pytest, in a **private GitHub repo**. |
| Q1 | Enclosure | Beaker sits on the hot plate inside a **lidded plastic tote**, and the **beaker has a lid**. |
| Q2 | Quality goal | **Smooth, reliable cooling rate** (for example, exactly 0.5 or 1.0 °C/h) with small ripple matters more than staying in a ±band. Treat this as a working assumption. |
| Q5 | Sensor | Stainless waterproof DS18B20 probe, about halfway down into the beaker. |
| Q6 | Range | Operating range **30–80 °C**. Room is about **20 °C**. |
| Q7 | Logging | Over Wi-Fi, through the dashboard's IndexedDB logger (and a Python WebSocket logger). |
| Q8 | Docs | **Yes**: write-ups and documentation are part of the deliverables. |
| Q4 | PWM period | Not fixed at 20 s. It's a parameter the simulator should help choose. |

**Repo note:** Stage 0 is done. The plan, model specs, test plan and analysis scripts now live in this repo (`docs/`, `research/analysis/`), and the raw logs are in `data/logs/`.

### What the enclosure changes in the physics
- **The tote's air is its own thermal node.** Inside a closed tote, the hot plate and beaker warm the air around them. So "ambient" for the beaker is a slowly drifting tote-air temperature, which sits above room temperature and lags behind it by hours. The theoretical model should include a tote-air state, with room temperature as the outer boundary.
- **A beaker lid makes evaporation much smaller,** and condensate drips back. Evaporation may stop being the dominant loss, so the loss curve may look closer to linear than the "roughly exponential" guess. The data will tell us.
- **A slow, smooth cooling rate is the main target,** so the simulator needs metrics for *rate* tracking (see Stage 3), not just temperature error.

---

## 2. What the existing firmware and data tell us

From `Rotary-Crystalizer/src` (this copy may be older than what's on your board):

- **The PWM period is 2 s, not 20 s** (`HEATER_PWM_PERIOD_MS = 2000`, the `SlowPWM` class). The period restarts on its own clock, independent of controller updates.
- **The controller runs at each sensor conversion**, about every 0.75 s (12-bit DS18B20), with dt clamped to 0.05–5 s.
- **The PID is already fairly sophisticated:** derivative on measurement using a least-squares slope over a 30 s window, separate rising/falling Kd (15 / 5), an integrator that only learns within ±3 °C of the setpoint plus conditional integration, and output clamped to 0–1. Current gains are Kp 0.05 and Ki 0.0003.
- **There is no setpoint ramp yet**: targets are steps.
- **The data is newer than this code.** `session_15.csv` has `control_mode` (manual/automatic), `manual_power`, `sensor_valid`, `safety_latched` and `temperature_rate` columns that this `main.cpp` doesn't produce. **[D-2.1] Is there a newer firmware version somewhere?** If so, please add it. The simulator's first realistic controller will be a port of it.
- **Data formats vary across logs** (`heatingPower` vs `heating_power`, ISO timestamps with and without `Z`, some logs with no power column). The backend needs one loader that normalizes all of them (`load_log`, §5).
- One quick sanity number, without deeper analysis: in `session_4.csv` the bath holds 50 °C at about **14% power (roughly 25 W)**. That's a useful anchor for the loss model.

**Consequence for the plan:** the first realistic controller in the simulator will be a faithful **Python port of `PIDController.hpp` + `SlowPWM`**. Running it against the logged setpoints and comparing to the logged temperature is a strong closed-loop check on the models.

---

## 3. The two starting models (specified in a separate thread)

The models are being written up in [their own thread](https://claude.ai/code/project/chan_01SWhqH9Av95tUQSgJx4qd1K?overviewTab=parasol&parasolOver=cmsg_01SWhqH9Av95tUQSgJx4qd1K6srN9nHQpayYTv3PoeQUVB), now in `docs/models/`:

1. **Theoretical model** ([model-A-theoretical.md](../models/model-A-theoretical.md)): the lumped energy balance from draft 1 §1, updated for the tote and lid. States are `T_plate, T_water, T_probe, T_tote`, plus a `hold_power(T, T_room, params)` helper for feedforward.
2. **Data-driven model** ([model-B-data-driven.md](../models/model-B-data-driven.md)): identified from your logs, as first-order or second-order-plus-dead-time fits. It needs pure dead time, which is handled by `input_delay_s` (§4.2).

Implementation details are in [model-implementation-guide.md](../models/model-implementation-guide.md): seven registry names (`theoretical_4node/3node/1node`, `empirical_fopdt/sopdt/sopdt_tote/arx`), models in code with parameter sets kept separately in `configs/models/<model>__<set>.toml`, `InitialConditions` modes (rest, steady, explicit) with `u_before_start_W` to seed the delay FIFO, and the `fit()` signature. Rough fitted constants are in [model-B-rough-constants.md](../models/model-B-rough-constants.md). Where the guide and this roadmap's §4.2/§5 disagree, this roadmap wins.

This roadmap only constrains them in one way: **both must implement the model interface in §4**, so they're interchangeable in every simulation, sweep and GUI view.

---

## 3a. Modeling philosophy: robust control over a family of models

**The goal is a controller that works on the real bath, not a perfect simulation of it.** The models are tools for getting there, and three facts shape how we use them.

1. **Some physics parameters can't be identified from temperature data, and that's fine.** When the data can't separate two parameters, it's because they produce the same measured temperature. For example, plate heat capacity and plate-to-water resistance only show up as their product, the plate time constant (about 170–200 s). A controller sees only measured temperature, so it can't tell them apart either. The quantities that matter for control are the gain, the lags, the delay, and the slow drifts, and those *are* identifiable.
2. **A controller tuned against one model is tuned for a plant that doesn't exist.** Tuning against a spread of plausible plants gives margin. This is the core idea of robust control, and the practical counterpart of gain and phase margins.
3. **The spread must bracket reality,** so it is anchored to measured data rather than invented.

**The model family (built in Stage 5, used from Stage 6):**
- **Physics members:** sample `theoretical_4node` parameters across physically sensible ranges (each parameter's `Param` min/max, or narrower "plausible" ranges where we have them). Then **keep only the samples that replay the logged sessions acceptably**, for example ≤ 0.3 °C RMS on sessions 4 and 5. The survivors all agree with what has been measured, but differ where the data is silent: multi-hour tote warming, behavior near 80 °C, plate temperature.
- **Data-driven members:** `empirical_sopdt` (and later `empirical_sopdt_tote` / the measured-tote model) at their fitted values.
- **What-if variants**, run separately rather than mixed in: different liquid volume, salt-solution properties, open beaker (`k_evap` raised, `rh_surround` lowered), tote lid off (3-node).

**Why keep the physics model at all?** It's the only source of physically sensible behavior outside the logged conditions: the tote slowly warming over a multi-day run, losses that change across 30–80 °C, a different volume or a salt solution. The data-driven model can't make up behavior it never saw.

**What we don't do:** chase every physics parameter with elaborate experiments. A parameter is measured only if it's cheap (water mass, heater watts, beaker weighing for `k_evap`). It's fitted only if the data identifies it. Everything else stays a range.

---

## 4. Architecture: swappable models, solvers and controllers

### 4.1 Can the solver really be separated from the model?

**Yes, for almost everything.** That's the standard way ODE software is built. A *model* only answers "given the current state and inputs, how fast is each state changing?" A *solver* only answers "given a function like that, how do I advance it by dt?" RK4 doesn't care whether it's integrating a thermal model or a pendulum.

There are two honest caveats, and the design handles both explicitly instead of hiding them:

1. **Not every model is an ODE.** A data-driven model is often a *discrete-time* model (`x[k+1] = f(x[k], u[k])`, such as ARX or a fitted transfer function). It steps itself and doesn't need an ODE solver. So there are two model kinds:
   - `ContinuousModel`: provides `derivatives(t, x, u, env)` and needs a `Solver`.
   - `DiscreteModel`: provides `step(x, u, env, dt)` and runs as-is.
   The run loop only sees a common `Stepper` interface. A continuous model gets wrapped together with a solver into a `Stepper`; a discrete model already is one.
2. **Some fast solvers need extra things from the model.** The exact-discretization solver needs the model's linear matrices (A, B). A Numba solver needs a compilable derivative function. Models **declare optional capabilities** (`linearize()`, `numba_derivatives()`), and each solver declares what it requires. `validate()` (§5) gives a clear error like "solver `exact_zoh` needs a model that supports `linearize`", rather than failing deep inside a run.

### 4.2 Interfaces (sketch, Python)

*The controller part was updated on 24 Dec 2026. See the addendum to Stage 2 in §8.*

```python
# ---- Models ---------------------------------------------------------------
class Model(Protocol):
    name: str
    Params: type  # dataclass of physical params, each with unit, bounds, doc
    state_names: tuple[str, ...]  # e.g. ("T_plate", "T_water", "T_probe", "T_tote")

    def initial_state(self, params, init: InitialConditions) -> np.ndarray: ...
    env_inputs: tuple[str, ...]  # Env fields the model reads, e.g. ("T_room", "stirrer_on")
    def outputs(self, x, env, params) -> dict[str, float]:
        """Named observables. Must include 'T_probe' (what the sensor sees).
        May also include 'T_water', 'P_loss', etc. for plotting.
        Takes env because empirical models report T_probe = T_room + x2."""


class ContinuousModel(Model):
    def derivatives(self, t, x, u_heater_W, env, params) -> np.ndarray: ...
    # optional capabilities
    def linearize(self, x_op, params) -> tuple[A, B, C, D]: ...  # inputs per linear_inputs
    def numba_derivatives(self): ...


class DiscreteModel(Model):
    native_dt: float

    def step(self, x, u_heater_W, env, dt, params) -> np.ndarray: ...


# Any model may set input_delay_s (default 0). The run loop then keeps a FIFO
# of past heater watts and passes the delayed value in, so pure dead time
# never has to be handled inside a solver.


# ---- Solvers --------------------------------------------------------------
class Solver(Protocol):
    name: str
    requires: frozenset[str]  # e.g. {"linearize"}

    def advance(self, model, params, t, x, u, env, t_end) -> np.ndarray:
        """Advance from t to t_end with input u held constant."""


# ---- Controllers (as in draft 1, unchanged) -------------------------------
class Controller:
    # Param(...) class attributes become sliders and config keys
    def reset(self): ...
    def update(self, ctx) -> float:  # ctx: t, dt, setpoint, measured, profile
        ...
```

Key point: **the input `u` is always held constant over each solver call.** The run loop splits time at every event (controller update, PWM edge, sensor sample) and calls `advance` between events. That way solvers never see a discontinuity in the middle of a step, which is what keeps fixed-step RK4 accurate and adaptive SciPy solvers fast.

`env` carries external inputs over time: room temperature, the stirrer state, and a `signals` mapping for measured disturbances such as tote-air temperature. *(Stage 1 note: the built interfaces are documented in `docs/architecture.md`.)*

### 4.3 The full block diagram, with swap points marked

```
 [Profile]  setpoint(t) ────────────────┐
 [Profile]  room_temp(t) ──env──┐        ▼
                                │   [Controller] ──u∈[0,1]──► [Actuator] ──heater W──┐
 [Sensor] ◄──T_probe── [Model + Solver = Stepper] ◄─────────────────────────────────┘
    │  lag? quantize, noise, sample timing                ▲
    └──────── measured ──► Controller                     └── env
```

Swappable blocks: **Model, Solver, Controller, Actuator, Sensor, Profiles**. Each one is chosen by name from a **registry**. Built-ins register themselves; user files in `models/` and `controllers/` are discovered and can be hot-reloaded.

> **[D-4.1] Where does the probe's thermal lag live?** (a) In the model, as a state (it's physical heat capacity); or (b) in the sensor block, as a filter.
> **Recommendation: (a)**, because the data-driven model will fit it together with everything else. The sensor block keeps only digital effects: 0.0625 °C quantization, noise, 0.75 s conversion timing, dropped reads.
>
> **[D-4.2] Model inputs in watts or duty?** **Recommendation: watts.** The actuator converts duty to watts (rated power × efficiency). That keeps "how good is the hot plate" out of the thermal model and lets one model work with different heaters.

### 4.4 Package layout (updated)

```
bathsim/
  api.py                # the public API (§5) — the ONLY module the GUI imports
  core/
    scenario.py         # Scenario + spec dataclasses, dotted-path get/set, TOML io
    registry.py         # model/solver/controller/actuator/sensor registries + discovery
    simulate.py         # event-driven run loop -> SimResult
    result.py           # SimResult, decimation, save/load
    metrics.py
    params.py           # Param descriptor (value, unit, min, max, log, doc)
  models/               # theoretical.py, data_driven.py (+ user models)
  solvers/              # euler.py, rk4.py, scipy_ivp.py, (later) exact_zoh.py, numba_rk4.py
  actuators/            # averaged.py, slow_pwm.py, direct_onoff.py
  sensors/              # ds18b20.py, ideal.py
  profiles/             # building blocks + recipe loader
  controllers/          # bang_bang.py, pid_basic.py, rotary_pid_port.py, ...
  data/                 # log loaders (normalizes all CSV formats), measured-run type
  sysid/                # fitting (filled in per the models thread)
  gui/                  # PySide6 app; imports bathsim.api only
docs/                   # write-ups (see §7)
configs/                # default scenario, recipes
tests/
```

---

## 5. Backend public API

The rule: **the GUI, CLI scripts and notebooks all use `bathsim.api` and nothing else.** If the GUI needs something, it gets added here first. That keeps the front end a pure view of the backend.

The design has two layers:
- **A functional core.** A `Scenario` is a complete, serializable description of one run. `simulate(scenario)` is a pure function: same scenario and seed, same result. This is easy to test, sweep and run in parallel.
- **A thin stateful `Session` facade** for interactive use (the GUI). It holds "the current scenario", applies edits like `choose_model()` or `set_param()`, reruns, and emits change notifications. It's implemented entirely on top of the functional core.

### 5.1 Functional API

| Function | Purpose |
|---|---|
| `list_models()`, `list_solvers()`, `list_controllers()`, `list_actuators()`, `list_sensors()` | Return registry entries: name, description, and for solvers, `requires`. |
| `describe(component_or_scenario) -> ParamTree` | Every adjustable value with dotted path, value, unit, min/max, log-scale flag, doc string. **The GUI builds its panels from this**, so new models and controllers get sliders automatically. |
| `load_scenario(path)`, `save_scenario(scn, path)`, `default_scenario()` | TOML round trip. |
| `scn.with_value("controller.params.Kp", 0.04)` | Returns a modified copy. Dotted paths address anything: `model.name`, `model.params.C_water`, `solver.options.dt`, `actuator.period_s`, `initial.T_water`, `setpoint.segments[2].rate`, `sim.t_end`. |
| `validate(scn) -> list[Issue]` | Missing params, out-of-range values, solver/model capability mismatches, sim window shorter than one controller period, etc. |
| `simulate(scn, *, progress=None, cancel=None) -> SimResult` | Run one simulation. `progress(fraction)` and a cancel token let the GUI show progress and abandon stale runs. |
| `SimResult` | `.t`, `.signals` (dict of named arrays: temperatures from `model.outputs`, measured, setpoint, duty, heater state, room/tote temperature, controller internals the controller chooses to expose), `.scenario` (exact copy), `.metrics()`, `.decimate(n_points)`, `.to_dataframe()`, `.save()` |
| `compute_metrics(result, window=None) -> dict` | Overshoot, settling time, RMS error, **rate-tracking error**, ripple, reversal count (§8 Stage 3). |
| `sweep(scn, grid: dict[path, values], metrics=[...], workers=N) -> SweepResult` | Parameter sweeps, in parallel. |
| `compare(results, metrics=...)` | Table and aligned signals for overlaying several runs (for example, the same controller on both models). |
| `make_ensemble(...)`, `load_ensemble(path)`, `run_ensemble(scn, ens, metrics)` | Model family anchored to logged data, and worst-case evaluation across it (§3a, Stage 5). |
| `load_log(path) -> MeasuredRun` | Reads any of your CSV formats into one normalized type: `t`, temperature, target, duty, optional mode/PID terms. |
| `replay(scn, run: MeasuredRun, mode="open_loop")` | Drive the model with the **logged heater duty** and compare to the logged temperature. That's the core model-validation tool. `mode="closed_loop"` instead feeds the logged *setpoint* to the scenario's controller. |
| `fit(scn, runs, params=[...]) -> FitResult` | System identification. Details come from the models thread. |

### 5.2 Session facade (for the GUI)

*Built in Stage 3. See the addendum there.*

```python
s = Session(default_scenario())
s.choose_model("theoretical")  # -> resets model params to that model's defaults
s.choose_solver("rk4", dt=0.25)
s.choose_controller("controllers/rotary_pid_port.py")
s.set_param("controller.params.Kp", 0.04)
s.set_setpoint(Profile.start(20).step_to(60).hold(h=2).ramp_to(30, rate=-0.5))
s.set_window(0, 6 * 3600)
s.pin_result("baseline")  # keep for overlay
result = s.run()  # or s.run_async(callback) in a worker thread
s.on_change(callback)  # GUI subscribes to updates
s.undo()
s.redo()  # cheap, because scenarios are immutable copies
```

> **[D-5.1] Is this the right split** (pure `simulate(scenario)` plus a `Session` facade)? The alternative is a single stateful `Simulator` object. I recommend the split: it keeps sweeps, tests and the GUI all using one code path.
>
> **[D-5.2] Should the API also be reachable from outside Python** (for example, a small local HTTP/WebSocket server so a browser page could drive the simulator, like your dashboard)? I recommend not in v1, with the API kept serializable so it's easy to add later.

---

## 6. Heater input: averaged power or on/off edges?

*Partly replaced on 24 Dec 2026: the averaged actuator has no added delay, and the duty changes only at the start of a PWM period. See the addendum to Stage 2 in §8.*

**Short answer: use averaged power by default, keep exact on/off edges as a switchable option, and let the simulator prove when the difference doesn't matter.** Both are just different `Actuator` blocks, so this costs almost nothing.

**Why averaged power is usually fine here.** The plate and water act as a low-pass filter on the heater's square wave. With your current **2 s** period, the switching frequency (0.5 Hz) is far above the system's corner frequency: the thermal time constants are minutes, a corner around 0.001–0.01 Hz. A first-order filter knocks a 0.5 Hz ripple down by a factor of tens to hundreds before it even reaches the water, and the water and probe filter it again. The ripple left at the probe will be far below the sensor's 0.0625 °C resolution. Model A puts numbers on it: the water ripple is about **3×10⁻⁵ °C at a 2 s period** and about **0.003 °C at 20 s**, both below the sensor's resolution. In that regime, `P_in = duty × η × P_rated` is the same as the edges, for all practical purposes. The one effect of averaging that does matter is the **half-period delay**, covered below. That's the averaging approximation you've been using, and your instinct is right.

**When edges matter:**
- **Long periods.** At 20 s+, the ripple starts to show, especially at the plate.
- **The period itself adds lag.** A new duty command can take up to one period to take effect, and that lag affects stability margins. Averaging hides this unless we model it (a half-period delay is a good approximation).
- **Very small duties** (1–3%) at short periods can get distorted in reality by SSR zero-crossing switching (each on-time is rounded to whole mains half-cycles, about 8.3 ms). That's negligible at 2 s.
- **The plate's own temperature swing**, if you ever care about it (the plate is the hottest point, and could matter for local boiling or crystal growth on the bottom).

**What we build:**
- `AveragedActuator`: `P = duty × η × P_rated`, with an optional `delay_s` (default half the period). Smooth input means bigger solver steps, works with adaptive solvers, and is the fastest option. **Default.**
- `SlowPWMActuator`: an exact port of your `SlowPWM` class (free-running period, on for `duty × period` at the start of each cycle). The run loop splits time at every edge, so there's no accuracy loss.
- **A test plus a write-up** that run both on the same scenario for periods of 2, 5, 10, 20 and 60 s and plot the difference at the probe. This shows exactly where the approximation stops being good, and it's a nice concrete demonstration of low-pass filtering from your signals course.

> **[D-6.1] Approve averaged as the default, with exact PWM as an option and the comparison study above?**

---

## 7. Documentation plan

The repo has a `docs/` folder written alongside the code, and each stage adds to it:
- `docs/architecture.md`: the blocks, interfaces and API (from §4–§5 of this plan, kept current).
- `docs/models/theoretical.md`, `docs/models/data_driven.md`: from the models thread, updated as fits improve.
- `docs/numerics.md`: how RK4 works, why we split time at events, stability and step-size checks, what the validation tests prove.
- `docs/heater-averaging.md`: the study from §6.
- `docs/control/*.md`: one note per controller explored in Stage 6 (what it is, the theory, how it performed in sim and on hardware).
- `docs/experiments.md`: protocols for real-world tests (step test, hold tests, pulse tests) so data is always collected the same way.

Docstrings follow one style (**[D-7.1]** NumPy style recommended), and `mkdocs` could render it all into a browsable site later (optional).

---

## 8. Roadmap (updated stages)

Each stage ends with something runnable **and** a doc. The backend comes first. A small tuning window is Stage 3c, and the full GUI is Stage 7.

### Stage 0: Skeleton
Repo (private, on GitHub), `pyproject.toml`, uv, pytest, ruff, the package layout from §4.4, empty `docs/`. Move the `plan/` files into `docs/plan/`.
- **Needs:** GitHub connected.

### Stage 1: Core interfaces + theoretical model + RK4
- `Model`/`ContinuousModel`/`DiscreteModel`, `Solver`, `Stepper`, `Param`, registry.
- Theoretical model per its spec doc. Solvers: Euler (as a deliberately bad baseline), RK4, SciPy `solve_ivp` (reference).
- **Validation tests:** energy conservation; agreement with an analytic solution for a 1-state linear case; convergence order (RK4 error drops about 16× when dt halves); RK4 vs SciPy agreement; never cooling below the boundary temperature; **swap test** (every registered solver runs every compatible model and they agree).
- **Deliverable:** open-loop heat-then-cool plot of all states. `docs/numerics.md`.
- **Decisions:** D-4.1, D-4.2, **[D-1.1]** default dt (recommendation: 0.25 s with averaged input; check with the convergence test).

### Stage 2: Closed loop
- Event-driven run loop, `Scenario`, `SimResult`.
- Actuators: averaged (default) and exact slow PWM. Sensor: DS18B20 (quantization, noise, 0.75 s timing).
- Controllers: bang-bang, bang-bang with hysteresis, **`rotary_pid_port.py`** (a faithful port of your firmware PID).
- **Deliverable:** `scripts/run.py scenario.toml` → plot. The §6 heater-averaging study and `docs/heater-averaging.md`.
- **Decisions:** D-6.1, D-2.1 (newer firmware?), **[D-2.2]** what the controller's `ctx` exposes (draft 1 recommendation stands: t, dt, setpoint, measured, plus profile lookahead; no access to true states).

> **Addendum to Stage 2 (24 Dec 2026).** Approved by Tommy with the [Stage 2 plan](stage-2-plan.md). Where these differ from the text above or from §4 to §6, these apply.
>
> | What changed | Before | Now | Why |
> |---|---|---|---|
> | When the controller decides (S2-D1) | At every sensor reading, about every 0.8 s, with a new duty taking effect partway through a PWM period | Once at the start of each PWM period, and that duty holds for the whole period | Tommy's decision. The PWM period becomes the controller's sample time. Deciding at every reading stays available only for replaying old logs |
> | Delay in the averaged actuator (S2-D4, §6) | Half a PWM period by default | None | Holding one duty for the whole period already contains the wait. The relay's on-time comes at the start of the period, so a further delay would be wrong |
> | What the controller sees (S2-D2, was D-2.2) | Time, `dt`, setpoint, reading, profile lookahead | The same, plus every reading since the last decision and any extra real sensors | With long PWM periods, one reading per decision is too few for a slope estimate |
> | Setpoints (S2-D5) | None until Stage 3 | `constant`, `step` and `ramp` | Slow cooling is the project's goal, so the first closed loop should run a ramp |
> | `Session` (S2-D6, §5.2) | Stage not specified | Built in Stage 7 | Only the GUI needs it |
> | Controller parameters (§4.2) | `Param(...)` class attributes | A `Params` dataclass, the same as models | One system for ranges, files and sliders |
> | Actuators (§4.4) | `averaged`, `slow_pwm`, `direct_onoff` | `averaged`, `slow_pwm` | An on/off controller returns a duty of 0 or 1, so it needs no actuator of its own |
> | Run command | `scripts/run.py scenario.toml` | `bathsim run scenario.toml` | The package already had a `bathsim` command |
> | When averaging is safe (§6) | "Fine" at 2 s, with ripple starting to show at 20 s and above | Up to a 5 s period. Use `slow_pwm` above that and for final checks | Measured in [heater-averaging.md](../heater-averaging.md): over a full heat-up the gap passes one sensor step at 10 s |
> | Hot reload of controller files (§4.3) | Stage not specified | Files load in Stage 2, reload on save in Stage 7 | Only the GUI needs it |

### Stage 3: Profiles, metrics, results
- Profile building blocks (step, hold, ramp by rate, piecewise, function), `slope(t)`, TOML recipes. Room-temperature profiles (constant, day/night sine, from a log).
- **Metrics built for your goal:**
  - **Rate-tracking error**: actual vs. commanded cooling rate (°C/h) over sliding windows (for example, 10 and 60 min), mean and worst case.
  - **Ripple**: peak-to-peak and RMS of temperature after removing the commanded ramp.
  - **Reversal count**: how often the bath warms up during a cooling ramp, by more than a threshold.
  - Classic metrics: overshoot, settling time, steady-state error, duty statistics.
  - Each is computed on both the *true* water temperature and the *measured* signal, because quantization makes the measured signal look worse than reality.
- **Deliverable:** full recipe (heat → hold → multi-day ramp) with metrics table.
- **Decisions:** **[D-3.1]** default thresholds (for example, a reversal counts if it's > 0.05 °C). **[D-3.2]** sliding-window length for rate error.

> **Addendum to Stage 3 (24 Dec 2026).** The `constant`, `step` and `ramp` setpoints moved to Stage 2 (S2-D5). Stage 3 still adds hold, piecewise and function profiles, chained recipes, room-temperature profiles and all the metrics.

> **Second addendum to Stage 3 (24 Dec 2026).** Stage 3 now also builds the `Session` object from §5.2, which S2-D6 had put in Stage 7. Tommy wants the backend complete and ready for a front end, not extended later. It covers the current scenario, latest and pinned results, undo and redo, background runs that can be cancelled, change notifications, and reloading a controller file on request. It is tested without a GUI. Watching files for changes stays with the front end.

> **Third addendum to Stage 3 (25 Dec 2026).** Approved by Tommy with the [Stage 3 plan](stage-3-plan.md). Where these differ from the text above or from §4 and §5, these apply.
>
> | What changed | Before | Now | Why |
> |---|---|---|---|
> | Function profiles (S3-D2) | Any Python function of time | A `points` list, typed in or read from a CSV | A function can't be saved in a scenario file or run in C++ |
> | Recipe timing (S3-D1) | Not specified | Recipes follow the clock and never wait for the bath | The target is known in advance, and the C++ engine and firmware stay simple |
> | What the controller sees (S3-D3) | Time, target, readings, lookahead | The same, plus `ctx.setpoint_rate` | Feedforward needs the slope. Adding it later would change the C++ header all controllers share |
> | Room temperature (S3-D4) | One number in `[initial]` | The same, or a `[room]` section when it changes | One fact, one place |
> | Rate-error window (S3-D5, was D-3.2) | Open | 10 min as the main score, 60 min beside it | A 60 min window hides oscillation |
> | Reversals (S3-D6, was D-3.1) | Open | A climb of more than 0.05 °C, with readings averaged over 1 min first | Raw readings flicker between sensor steps |
> | Which temperature is scored (S3-D7) | True water and measured | True *probe* and measured | The data-driven models have no water temperature, and the scores agree to within about 2% |
> | `progress` and `cancel`, `describe()` for a whole scenario (§5.1) | Stage not specified | Built in Stage 3 | `Session` and the Stage 3c sliders need them |

> **Fourth addendum to Stage 3 (28 Dec 2026).** The main rate-error window (S3-D5) is now 3 min instead of 10, and 10 min only for sensor readings. Tommy decided this after comparing windows from 1 to 10 min: 10 min flattens real swings, and rounding disturbs shorter windows on readings. See [metrics.md](../metrics.md#why-3-minutes).

### Stage 3b: C++ engine
*Added 24 Dec 2026.* The goal is a 3-day run in well under a second, so changing a constant updates the plot live.

- **What moves to C++:** the event loop, solver, models, sensor, heater, target profiles and controllers. **What stays in Python:** scenario files, parameter descriptions, metrics, `Session`, log loading and fitting.
- **The Python engine stays as the reference.** The same scenario runs on both engines, and the tests compare them. `bathsim.api` doesn't change. The engine is one more scenario setting, so any front end works with either. Features added after Stage 3b may exist only in C++; `validate()` then says so clearly.
- **Built on its own branch, in a `cpp/` folder,** and merged once it matches. Two long-lived branches would drift apart, and the comparison tests need both engines together.
- **Each controller is its own small library** (a DLL on Windows), loaded while the program runs. The engine and controllers share only a small header. Changing a controller recompiles one file and leaves the engine alone. Python controllers still work, more slowly.
- **Controller files avoid Arduino-specific code,** so the firmware can use the same file.
- **Runs on Windows and Linux, including WSL.** CMake builds it, the code is standard C++, and the few differences (exporting and loading controller libraries) stay in one place. CI builds and tests on both systems. Windows and Linux builds are separate files, so each needs its own build. Results are compared within a tolerance, because the last digits can differ between compilers.

Prototype timings (cloud machine, 4-node model with the firmware PID):

| Version | 2 h run | 3-day run |
|---|---|---|
| Python today | 0.87 s | 36 s |
| C++ engine, Python controller | 0.04 s | 1.5 s |
| C++ engine, C++ controller | 0.005 s | 0.17 s |

Compiling only the solver step gave 1.7x, because most of the remaining time is the Python event loop. That is why the whole loop moves.

| What changes | Rebuild |
|---|---|
| Constants, targets, starting conditions, time window, choice of model or controller | None |
| Controller logic | That controller only: about 0.2 s in the prototype |
| Model equations, solver, sensor or heater behavior | The changed engine file, then a relink: under 1 s in the prototype |
| The functions Python can call on the engine | The binding file: about 8 s in the prototype |
| The shared controller header | The engine and every controller |

- **Done when:** both engines agree on every test scenario to a tolerance set in the stage plan, on both Windows and Linux, and a 3-day run with a C++ controller takes under 1 s on Tommy's PC.
- **Decisions:** **[D-3b.1]** library connecting C++ to Python (pybind11 or nanobind). **[D-3b.2]** Windows compiler (the build tool is CMake). **[D-3b.3]** `double` in the simulator and `float` on the board, or the same type in both.

> **Addendum to Stage 3b (25 Dec 2026).** The [Stage 3b plan](stage-3b-plan.md) is approved. Linux and WSL come first, and native Windows moves to the new Stage 3d. Decisions: nanobind (D-3b.1), `double` in the simulator and on the board (D-3b.3). D-3b.2, the Windows compiler, is now part of Stage 3d. Built in PRs 21 to 24.

> **Second addendum to Stage 3b (25 Dec 2026).** Tommy's decision: only the C++ engine and C++ controllers from now on ([plan](cpp-only-plan.md), PRs 26 to 30). The Python engine matched the C++ one on every test and is deleted, so it no longer stays as the reference. Its saved results, exact solutions and SciPy check the engine instead. The engine lives in `engine/`, and new engine features go there only.

### Stage 3c: Tuning window
*Added 24 Dec 2026.* A small PySide6 + pyqtgraph window: one plot of temperature and target, and sliders for the controller's constants, made from `describe()`. Each change reruns the scenario through `Session`. Stage 7 grows it into the full GUI.

### Stage 3d: Native Windows build of the engine
*Added 25 Dec 2026.* Starts once the Linux version is stable. Choose the compiler (recommended: Visual Studio Build Tools), export and load controller libraries as DLLs, compile controller files on Windows, and add a Windows CI job that runs the same comparison tests. Until then, the C++ engine runs in WSL, and the Python engine runs everywhere.

> **Addendum to Stage 3d (25 Dec 2026).** With the Python engine gone, nothing runs on native Windows until this stage. If the tuning window works badly from WSL, this stage moves ahead.

> **Second addendum to Stage 3d (25 Dec 2026).** Tommy's decision: 3d comes before 3c, and 3c is on hold, because he would rather build the real UI separately than a minimal window first. Decision D-3b.2: Microsoft's compiler (Visual Studio Build Tools). The checked mode for controllers (`BATHSIM_CHECKED=1`) stays Linux and WSL only.

### Stage 4: Light calibration (measure the easy things, fit what's identifiable)
Runs in parallel with Stage 3. `load_log`, `empirical_fopdt`/`empirical_sopdt` and the golden replays already exist from Stage 1. Per §3a, the aim is "plausible and anchored", not "every parameter pinned".
- **Measure, don't fit:** water mass (weigh it), real heater power (plug-in power meter; line voltage shifts it a few %), and `k_evap` (weigh the covered beaker before and after a long hold: `k_evap = (grams lost × 2400 J/g ÷ seconds) ÷ mean Δp`). These go into `docs/experiments/test-plan.md` (Test 0 and Test 2).
- **`fit()`** (spec in the model guide §4): simulation-error least squares over several runs together, delay by grid search. For the physics model, fit only identifiable combinations (plate time constant, plate leak, water-to-tote loss, probe lag) and report which parameters the data can't separate, rather than presenting them as precise.
- **Validate on held-out runs** (session 4 now, Test 3 later). A fit that matches one run with physically implausible numbers is rejected.
- Tote-air model variants (`empirical_sopdt_tote`, measured-tote model) once tote-air data exists. A second DS18B20 in the tote air is the single most useful sensor addition.
- `replay()` closed-loop with `rotary_pid_port` once Stage 2 exists.
- **Deliverable:** calibrated parameter sets (new TOML files, never code changes), overlay plots and an error table on training vs. held-out runs, and a short "what the data can and can't tell us" note in `docs/models/`.

### Stage 5: Speed + sweeps
- Profiling, then faster solvers as **new registry entries** (no model changes): `exact_zoh` (needs `linearize`), `numba_rk4` (needs `numba_derivatives`).
- Output decimation; `sweep()` with parallel workers.
- **Model-ensemble tool** (§3a):
  - `make_ensemble(model, ranges, n, accept=[(run, max_rms_C), ...], seed)` samples parameter sets (uniform or log-uniform per `Param.log`). It keeps those whose open-loop replay of each listed run is within tolerance, and returns the accepted parameter sets with their replay errors, plus how many were rejected.
  - Ensembles are saved as a folder of parameter-set TOMLs plus a manifest, so the GUI and later sessions can reuse them.
  - `run_ensemble(scenario, ensemble, metrics)` runs one scenario (controller + profile) across every member, the data-driven models included, in parallel. It reports per-member metrics and the **worst case**.
- **Targets:** under 50 ms for a 2-hour window, under 1 s for a 3-day run. With 100–200 members, that's what makes ensembles practical.
- **Decisions:** **[D-E1]** acceptance tolerance (recommendation: 0.3 °C RMS on each logged run). **[D-E2]** ensemble size (recommendation: about 100 accepted members). **[D-E3]** sampling ranges: `Param` limits, or narrower plausible ranges written down per parameter (recommendation: narrower ranges where we have a physical argument, `Param` limits otherwise).
- **Targets:** under 50 ms for a 2-hour window, under 1 s for a 3-day run.

> **Addendum to Stage 5 (24 Dec 2026).** The speed work moves to Stage 3b, as a C++ engine in place of `numba_rk4`. `exact_zoh` is dropped unless a need appears. Stage 5 keeps `sweep()`, output decimation and the model-ensemble tool.

### Stage 6: Control design (the learning core)
Order as in draft 1, now with the ramp-rate goal in focus:
1. Bang-bang (with hysteresis), at steady state **and** on a 0.5 °C/h ramp.
2. The current firmware PID as the baseline.
3. PI tuned from a first-order-plus-dead-time fit (SIMC/lambda rules).
4. Anti-windup variants.
5. **Feedforward from the model:** hold power at T plus the ramp term. I expect this to matter most for smooth cooling rates.
6. Profile-aware tracking (the controller knows the ramp slope), and a two-degree-of-freedom structure (setpoint filter + feedback).
7. Mode switching (warm-up at full power → bumpless hand-off).
8. Stretch goals: Smith predictor, gain scheduling over 30–80 °C, MPC.
- **Every controller is scored on its worst ensemble member** (rate-tracking error, ripple, reversals), not on one nominal model. A controller that only works on one model isn't trustworthy.
- Linear analysis with python-control (Bode, margins) alongside the simulations. Comparing linear margins with ensemble spread is a good write-up topic.
- **Deliverable:** `docs/control/` notes and a recommended controller plus constants for hardware, with a C++ translation checklist.

> **Addendum to Stage 6 (24 Dec 2026).** Ideas can be sketched as Python controllers. Those worth tuning or sweeping are written in C++ (Stage 3b), which the firmware can then use directly.

> **Second addendum to Stage 6 (25 Dec 2026).** All controllers are written in C++, from the first sketch on.

### Stage 7: GUI (PySide6 + pyqtgraph)
Built only on `bathsim.api` + `Session`:
- Plot of temperature vs. target, with duty/heater state below and rate (°C/h) optional below that.
- Panels auto-generated from `describe()`: model picker + params, solver picker + options, controller picker + params, actuator/sensor, initial conditions, time window, profile editor.
- Rerun on change in a worker thread, discarding stale runs. Live metrics. Pinned overlays. Overlay a real log, or `replay` it.
- **Decisions:** **[D-7.2]** layout (I'll sketch a mockup first).

> **Addendum to Stage 7 (24 Dec 2026).** Stage 7 now also builds the `Session` object from §5.2 (S2-D6): the current scenario, latest and pinned results, undo history, background runs and change notifications. It also adds reloading controller files on save.

> **Second addendum to Stage 7 (24 Dec 2026).** `Session` and controller reloading move to Stage 3, which replaces the addendum above. Stage 7 extends the Stage 3c window, and adds watching controller files and rebuilding C++ ones on save.

> **Third addendum to Stage 7 (25 Dec 2026).** Stage 7 comes next, before Stages 4 to 6, and takes the place of Stage 3c. Decisions and steps: [stage-7-gui-plan.md](stage-7-gui-plan.md).

### Stage 8: Back to hardware
- Translate the chosen controller to C++ in the firmware's existing structure (`PIDController.hpp`-style class).
- **Equivalence test:** feed one recorded input sequence to both the Python controller and the C++ class (compiled natively on your PC with a small stub for `Arduino.h`, no ESP32 needed) and check that the outputs match.
- Add setpoint ramp support to the firmware (it currently only takes step targets), and make the firmware log format match `load_log` exactly.
- Every hardware run feeds back into Stage 4 to refine the models.

> **Addendum to Stage 8 (24 Dec 2026).** The firmware must match the simulator's timing (S2-D1): choose one duty at the start of each PWM period, hold it for the whole period, and keep storing every sensor reading in between for the slope estimate. Tommy plans to make this change before the next hardware tests, so it may be done well before Stage 8.

> **Second addendum to Stage 8 (24 Dec 2026).** A controller written in C++ for the simulator is used by the firmware as is, with no hand translation. The equivalence test then checks that it behaves the same on the board, mainly timing and number precision.

### Dependencies

| Stage | Depends on | Size |
|---|---|---|
| 0 Skeleton | GitHub connected | small |
| 1 Interfaces + theoretical model | 0, model spec | medium |
| 2 Closed loop | 1 | medium |
| 3 Profiles + metrics + `Session` | 2 | medium |
| 3b C++ engine | 3 | medium |
| 3c Tuning window | 3b | small |
| 3d Windows build | 3b, stable on Linux | small |
| 4 Light calibration | 1, new test data (parallel with 3) | small–medium |
| 5 Sweeps + model ensemble | 3b, 4 | small–medium |
| 6 Control design | 3–5 | open-ended |
| 7 GUI | 3c, 5 | medium |
| 8 Hardware | 6 | medium |

---

## 9. Open decisions, in one list

- **[D-2.1]** Is there newer firmware than the copy you shared (the logs have manual mode and a safety latch)?
- **[D-2.2]** Controller `ctx` contents (recommendation unchanged from draft 1).
- **[D-4.1]** Probe lag in the model (recommended) or the sensor block?
- **[D-4.2]** Model input in watts (recommended) or duty?
- **[D-5.1]** Functional `simulate(scenario)` + `Session` facade (recommended)?
- **[D-5.2]** Non-Python access to the API: later, not v1 (recommended)?
- **[D-6.1]** Averaged heater input by default, exact PWM as an option, plus the comparison study (recommended)?
- **[D-7.1]** Docstring style (NumPy recommended).
- **[D-E1], [D-E2], [D-E3]** ensemble tolerance, size and sampling ranges (Stage 5).
- **[D-1.1], [D-7.2]** can wait until their stages.

## 10. Next steps
1. Stages 0 to 3 are done ([stage-1-plan.md](stage-1-plan.md), PRs 1–6; [stage-2-plan.md](stage-2-plan.md), PRs 9–13; [stage-3-plan.md](stage-3-plan.md), PRs 15–19).
2. The C++ engine (3b) is built, for Linux and WSL, and has replaced the Python one. Native Windows (3d) is built too. The tuning window (3c) is on hold.
3. In parallel on the hardware: Tests 0–2 from `docs/experiments/test-plan.md`, including weighing the beaker and measuring heater watts. Add a tote-air sensor if possible.
