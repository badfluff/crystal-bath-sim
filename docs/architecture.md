# Architecture (as built)

*Living document. Updated at the end of each stage. Stage 1 (open-loop core), Stage 2 (closed loop), Stage 3 (recipes, metrics, `Session`) and Stage 3b ([C++ engine](cpp-engine.md)) are done. Runs are described by [scenario files](scenarios.md).*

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

That is the open loop, where the heater power is known in advance. In the closed loop, a controller chooses it as the run goes:

```
 Setpoint(t) ──────────────┐
                           ▼
 Sensor ──readings──► Controller ──duty 0..1──► Actuator ──watts──► DelayLine ──► Stepper
   ▲                                                                                 │
   └──────────────────────────────── T_probe ◄────────────────────────────────────────┘
```

`run_closed_loop` jumps from event to event. At any one time the order is: the sensor samples, finished readings reach the controller, the controller decides, the result is recorded. The first decision happens when the first reading is ready (0.75 s), and PWM periods are counted from there.

```python
from bathsim import api
from bathsim.profiles.setpoints import Ramp

r = api.run_closed_loop("empirical_sopdt", "firmware_pid", Ramp(from_C=50, to_C=46, rate_C_per_h=0.5),
                        api.InitialConditions.steady(50, 20.6), t_end=8 * 3600)
r["T_probe"], r["measured"], r["duty"], r["i_term"]   # aligned with r.t
r.decisions["duty"]                                   # one entry per decision
```

![Bang-bang and the firmware PID heating to 50 °C](figures/stage2_step.png)

| Block | Module | Swappable by |
|---|---|---|
| Model | `bathsim/models/*` (base classes in `core/model.py`) | registry name (`MODELS`) |
| Parameter set | `bathsim/models/paramsets/*.toml`, `./configs/models/*.toml` | file `<model>__<set>.toml` |
| Solver | `bathsim/solvers/*` (base class in `core/solver.py`) | registry name (`SOLVERS`) |
| Sensor | `bathsim/sensors/*` (base class in `core/sensor.py`) | registry name (`SENSORS`) |
| Actuator | `bathsim/actuators/*` (base class in `core/actuator.py`) | registry name (`ACTUATORS`) |
| Controller | `bathsim/controllers/*` (base class in `core/controller.py`) | registry name (`CONTROLLERS`) |
| Controller check against a log | `controllers/replay.py` | (internal) |
| Delay line, signals | `core/signals.py` | (internal) |
| Setpoint | `bathsim/profiles/*` (base class in `core/setpoint.py`) | registry name (`SETPOINTS`) |
| Room temperature | `bathsim/profiles/rooms.py` (base class in `core/room.py`) | registry name (`ROOMS`) |
| Open-loop runner | `core/openloop.py` | (internal) |
| Closed-loop runner, Python engine | `core/closedloop.py` | (internal) |
| [C++ engine](cpp-engine.md) | `cpp/`, called from `cpp_engine.py` | `sim.engine` |
| Scenario | `core/scenario.py` (`Scenario`, `validate`, `simulate`) | TOML file |
| Your own controllers | `controllers/loader.py`, and `controllers/compiled.py` for [C++](cpp-controllers.md) | `controller.file` in a scenario |
| [Session](session.md) for front ends | `session.py` (`Session`, `Event`) | (internal) |
| Settings list for front ends | `core/settings.py` (`api.describe(scenario)`) | (internal) |
| Scores | `core/metrics.py` (`compute_metrics`, `compare`) | (internal) |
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

**Sensor**: `sample_time(k)` and `ready_time(k)` say when sample `k` is taken and when its reading arrives. `measure(T_probe) -> float` applies noise and rounding.

**Actuator**: `power(duty, t0, t1, origin) -> [(time, watts), ...]` lists the heater power and every change between `t0` and `t1`. The controller picks one duty per PWM period, so `t0` to `t1` is normally one period:

```python
>>> from bathsim.actuators.heater import Averaged, SlowPWM
>>> Averaged().power(0.25, 0, 2)
[(0.0, 45.0)]
>>> SlowPWM().power(0.25, 0, 2)
[(0.0, 180.0), (0.5, 0.0)]
```

The averaged heater is accurate up to a PWM period of about 5 s. Use `slow_pwm` for longer periods and for final checks ([study](heater-averaging.md)).

**Controller**: `update(ctx) -> duty`, called once at the start of each PWM period. `reset(initial_duty)` starts a new run, and `telemetry()` exposes internals such as the P, I and D terms. Controllers are the only blocks that remember things between calls, apart from a sensor's random noise.

`ctx` is a `ControlContext`: `t`, `dt`, `setpoint`, `measured`, `readings`, `setpoint_at(t)`, `setpoint_rate` and `signals`. Everything in it must also be available on the ESP32, so true water and plate temperatures are never included.

To check a controller against a real run, feed it a log:

```python
run = api.load_log("data/logs/session_2.csv")
ps = api.find_param_set("firmware_pid", "session2_2026-07-15")
out = api.replay_controller(FirmwarePID(ps.params), run)   # compare out.duty with run.duty
```

**Setpoint**: `pieces()` returns straight pieces (start time, start temperature, slope), and the run loop looks everything up in that list. `end_s` is when the target is finished, or `None`.

**Room**: `value(t)` gives the room temperature. The run loop gets it as one-minute steps.

**Env**: `T_room`, `stirrer_on`, and `signals` (a mapping reserved for measured disturbances such as tote-air temperature).

## Rules that keep blocks independent

1. Models see heater **watts**, never duty. Duty, PWM and rated power belong to the actuator.
2. Models never implement delays, quantization, noise or sample timing.
3. Solvers never see a discontinuity: the runner splits time at every input, delayed-input, env and record change, and looks values up at segment midpoints.
4. `bathsim.core` never imports matplotlib or Qt. Plotting lives in `bathsim/plotting.py`.
5. A new calibration is a new parameter-set file, never a code change.

## Built-in models (Stage 1)

See the generated [model reference](models/reference/README.md). `empirical_sopdt_tote`, `empirical_arx` and a measured-tote-air model arrive with fitting in Stage 4.
