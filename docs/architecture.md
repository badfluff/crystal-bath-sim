# Architecture (as built)

*Living document. Updated at the end of each stage. Stage 1 status: open-loop core done.*

## Blocks

```
           u_W(t) (PiecewiseConstant)                env(t) (Env or PiecewiseConstant of Env)
                 │                                              │
                 ▼                                              │
           DelayLine (model.input_delay_s)                      │
                 │ delayed watts                                ▼
                 └──────────────► Stepper = Model (+ Solver) ◄──┘
                                       │
                                       ▼
                              Trajectory (states, outputs, inputs)
```

Stage 2 adds a controller, actuator and sensor in front of the delay line (roadmap §4.3).

| Block | Module | Swappable by |
|---|---|---|
| Model | `bathsim/models/*` (base classes in `core/model.py`) | registry name (`MODELS`) |
| Parameter set | `bathsim/models/paramsets/*.toml`, `./configs/models/*.toml` | file `<model>__<set>.toml` |
| Solver | `bathsim/solvers/*` (base class in `core/solver.py`) | registry name (`SOLVERS`) |
| Delay line, signals | `core/signals.py` | (internal) |
| Open-loop runner | `core/openloop.py` | (internal) |
| Log loader | `data/logs.py` | (internal) |
| Public API | `bathsim/api.py` | the only module front ends import |

## Interfaces

**Model** (`ContinuousModel` or `DiscreteModel`)

| Member | Meaning |
|---|---|
| `Params` | frozen dataclass; fields declared with `param()` / `option()` carry unit, range, docs, source |
| `state_names`, `output_names` | state order; output keys (always includes `T_probe`) |
| `env_inputs` | which `Env` fields the model reads (checked by the runner) |
| `input_delay_s(p)` | pure dead time; the run loop's `DelayLine` applies it |
| `derivatives(t, x, u_heater_W, env, p)` | continuous models |
| `step(x, u_heater_W, env, dt, p)`, `native_dt` | discrete models |
| `outputs(x, env, p)` | named observables (takes `env` because empirical models add `T_room`) |
| `initial_state(p, init)` | `rest` / `steady` / `explicit` |
| optional `hold_power(T_probe, T_room, p)` | steady-state watts; used by `steady` init and future feedforward |
| optional `linearize(x_op, p)` | `(A, B, C, D)` with inputs ordered as `linear_inputs` |

**Solver**: `advance(model, p, x, u_W, env, t0, t1) -> x1` with input and env held constant. `requires` lists model capabilities it needs; `Stepper` checks them. Options are a `ParamsBase`, so they get GUI metadata too.

**Env**: `T_room`, `stirrer_on`, and `signals` (a mapping reserved for measured disturbances such as tote-air temperature).

## Rules that keep blocks independent

1. Models see heater **watts**, never duty. Duty, PWM and rated power belong to the actuator (Stage 2).
2. Models never implement delays, quantization, noise or sample timing.
3. Solvers never see a discontinuity: the runner splits time at every input, delayed-input, env and record change, and looks values up at segment midpoints.
4. `bathsim.core` never imports matplotlib or Qt. Plotting lives in `bathsim/plotting.py`.
5. A new calibration is a new parameter-set file, never a code change.

## Built-in models (Stage 1)

See the generated [model reference](models/reference/README.md). `empirical_sopdt_tote`, `empirical_arx` and a measured-tote-air model arrive with fitting in Stage 4.
