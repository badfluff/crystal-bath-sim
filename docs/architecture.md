# Architecture (as built)

*Living document. Updated at the end of each stage. Stages 1 to 3 and the [C++ engine](engine.md) are done.*

The simulator has two parts. The **engine** (`engine/`, C++) computes what happens over time. The **interface** (`src/bathsim/`, Python) does everything before and after a run. [The engine page](engine.md) explains how they work together.

## A run

```
 Setpoint(t) ──────────────┐
                           ▼
 Sensor ──readings──► Controller ──duty 0..1──► Heater ──watts──► dead time ──► Model + Solver ◄── room(t)
   ▲                                                                                 │
   └──────────────────────────────── T_probe ◄────────────────────────────────────────┘
```

The engine jumps from event to event. At any one time the order is: the sensor samples, finished readings reach the controller, the controller decides, the result is recorded. The first decision happens when the first reading is ready (0.75 s), and PWM periods are counted from there.

```python
from bathsim import api
from bathsim.profiles.setpoints import Ramp

r = api.run_closed_loop("empirical_sopdt", "firmware_pid", Ramp(from_C=50, to_C=46, rate_C_per_h=0.5),
                        api.InitialConditions.steady(50, 20.6), t_end=8 * 3600)
r["T_probe"], r["measured"], r["duty"], r["i_term"]   # aligned with r.t
r.decisions["duty"]                                   # one entry per decision
```

![Bang-bang and the firmware PID heating to 50 °C](figures/stage2_step.png)

`run_open_loop` does the same without a sensor and controller: the heater power is known in advance.

## Where things are

**The engine**, in `engine/`. Each block is chosen by name.

| Block | File |
|---|---|
| Models | `src/models/`, listed in `src/models.cpp` |
| Solvers, sensors, heaters | `src/solvers.cpp`, `src/sensor.cpp`, `src/heater.cpp` |
| Built-in controllers | `controllers/` |
| Closed loop, open loop | `src/loop.cpp`, `src/open_loop.cpp` |
| Steady states, linearization | `src/analysis.cpp` |

**The interface**, in `src/bathsim/`:

| Part | Module |
|---|---|
| Public API, the only module front ends import | `api.py` |
| The connection to the engine | `engine.py` |
| Prepare a run and pack its result | `core/closedloop.py`, `core/openloop.py` |
| [Scenarios](scenarios.md) | `core/scenario.py` |
| Settings list for front ends, `api.describe(scenario)` | `core/settings.py` |
| [Session](session.md) for front ends | `session.py` |
| [The window](gui.md) | `gui/` |
| Targets and room temperatures | `profiles/` |
| [Your own controllers](controllers.md): compile, load, replay a log | `controllers/` |
| [Scores](metrics.md) | `core/metrics.py` |
| Parameter sets, one file `<model>__<set>.toml` each | `paramsets/`, and your own in `configs/models/` and `configs/controllers/` |
| Logs from the hardware | `data/logs.py` |

## The blocks

**Model:** a list of states, and how fast each one changes for a given heater power, room temperature and stirrer. Its outputs always include `T_probe`.

**Sensor:** when each sample is taken, when its reading is ready, and what noise and rounding do to it.

**Heater** (called `actuator` in scenarios): turns the duty of one PWM period into watts. `slow_pwm` switches fully on, then off. `averaged` gives steady power, which is accurate up to a PWM period of about 5 s. Use `slow_pwm` for longer periods and for final checks ([study](heater-averaging.md)).

**Controller:** picks one duty at the start of each PWM period. Controllers are the only blocks that remember things between calls.

**Setpoint:** straight pieces, each with a start time, start temperature and slope.

**Room:** the room temperature, passed to the engine as one-minute steps.

## Rules that keep blocks independent

1. What computes over time is C++, in `engine/`. What happens before or after a run is Python.
2. Only `engine.py` and `bindings.cpp` cross between the two.
3. Models see heater **watts**, never duty. Duty, PWM and rated power belong to the heater.
4. Models never implement delays, rounding, noise or sample timing.
5. Solvers never see a jump: the loop splits time at every change of input and surroundings ([numerics](numerics.md)).
6. `bathsim.core` never imports matplotlib or Qt. Plotting lives in `bathsim/plotting.py`.
7. A new calibration is a new parameter-set file, never a code change.

The models are described in the generated [model reference](models/reference/README.md). Models with measured tote air arrive with fitting in Stage 4.
