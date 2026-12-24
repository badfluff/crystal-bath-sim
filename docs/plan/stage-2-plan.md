# Stage 2 implementation plan: the closed loop

*Draft 1, 24 Dec 2026. **Status: for discussion. No Stage 2 code is written yet.***
*Read with the [roadmap](crystal-bath-simulator-roadmap.md) (§4 to §6, §8), [architecture](../architecture.md) and the [Stage 1 plan](stage-1-plan.md).*

Items tagged **[S2-Dn]** are decisions for Tommy, each with a recommendation. They are collected in §7. Where this plan differs from the roadmap, this plan wins, and the difference is called out.

---

## 1. Goal

Stage 1 answers "given this heater power, what does the temperature do?" Stage 2 closes the loop: the controller reads a simulated sensor, picks a duty, and the heater acts on it, over and over.

**When Stage 2 is done you can** write a controller in a Python file, point a TOML file at it, run one command, and see temperature against target with the heater duty underneath.

```
 setpoint(t) ───────────────┐
                            ▼
 Sensor ──reading──►  Controller ──duty 0..1──►  Actuator ──watts──►  DelayLine ──►  Model + Solver
   ▲                                                                                      │
   └───────────────────────────────── T_probe ◄────────────────────────────────────────────┘
```

Everything right of the actuator exists already. Stage 2 adds the setpoint, sensor, controller, actuator and the loop that joins them.

---

## 2. What I checked before writing this

I built a throwaway closed loop from the Stage 1 code and a Python copy of your firmware PID, and compared it with your logs. None of it is in the repo.

**The firmware PID can be copied almost exactly.** I fed session 2's logged temperatures into the Python copy and compared its duty with the logged duty. They agree to 0.0016 RMS (0.16% of full power), using Kp 0.04, Ki 0.001, Kd 15 rising / 5 falling, a 30 s slope window and an 8 °C integral band.

**The closed loop predicts the overshoot you saw.** Session 2 climbed 5 °C past its 50 °C target, reaching about 55.0 °C when you set the target to 0. With those gains, the simulated loop on `empirical_sopdt` reaches 55.1 °C at the same moment. Nothing was fitted to session 2.

| Assumed room temperature | RMS error after the first 10 min | Temperature at the end (real: 55.0 °C) |
|---|---|---|
| 20.6 °C | 0.84 °C | 54.5 °C |
| 22 °C | 0.31 °C | 55.1 °C |
| 23 °C | 0.92 °C | 55.3 °C |

The caveat is that room temperature wasn't logged. 22 °C is my assumption (the lowest reading in the log), and the table shows how much it matters.

**The logs come from at least three controller versions.**

| Log | Settings recovered from the logged P, I and D terms |
|---|---|
| session 2 | Kp 0.04, Ki 0.001, Kd 15 / 5, 30 s window, 8 °C band |
| session 4 | Kp 0.05, Kd falling 5, 30 s window. Matches the firmware copy in the project files as far as the log can show |
| session 15 | Kp 0.05, Kd 15 / 5, about a **60 s** window, plus manual mode and a safety latch. **Newer than the copy we have** |

Session 5, the 14 July log and `pid_logs1` don't record the PID terms, and none of the gain sets I tried reproduce their duty. They stay useful for open-loop checks only, unless you remember the settings.

**An early look at the current gains.** With the project copy's gains (Kp 0.05, Ki 0.0003), the simulated bath still swings by about 1 °C peak to peak during the second hour of a run with a 1 °C setpoint step at 10 min. Cutting Ki to 0.00002 brings that to under 0.1 °C. This is one model and one test, so treat it as a preview of Stage 6, not advice for the board.

---

## 3. Design

### 3.1 The run loop

The loop is driven by events rather than a fixed tick. At each sensor reading, in this order:

1. The sensor reports a value.
2. The controller computes a duty in [0, 1]. The loop clamps it and also records the unclamped value.
3. The actuator receives the duty and says what watts it will output, and when they change, until the next reading.
4. Those watts go into the existing `DelayLine`, and the model advances to the next reading. Time is split at every change, exactly as in Stage 1.

**Timing [S2-D1].** Your firmware runs the controller each time a DS18B20 conversion finishes. The logs show a median gap of **0.82 s**. I'd make that the default sample period, with the reading describing the probe 0.75 s earlier, because that is how long a conversion takes.

One small overlap: the fitted models' 10 s delay already contains that 0.75 s, so it is counted twice. That is minor next to 10 s, and it errs toward making the loop slightly harder to control. A parameter turns it off.

### 3.2 Sensors

- `ds18b20` (default): sample period, conversion time, 0.0625 °C rounding, optional noise with a fixed seed. Noise defaults to 0.
- `ideal`: the exact value at the same sample times, to separate control problems from sensor problems.

The probe's thermal lag stays in the model, as decided in Stage 1.

### 3.3 Controllers

```python
@dataclass(frozen=True)
class PIParams(ParamsBase):
    Kp: float = param(0.05, unit="1/°C", min=0, max=1, doc="Duty per degree of error")
    Ki: float = param(0.00002, unit="1/(°C·s)", min=0, max=0.01, doc="Integral gain")

@register_controller("my_pi", description="Plain PI")
class MyPI(Controller):
    Params = PIParams

    def reset(self, initial_duty=0.0):
        self.integral = initial_duty

    def update(self, ctx) -> float:
        e = ctx.setpoint - ctx.measured
        self.integral += self.p.Ki * e * ctx.dt
        return self.p.Kp * e + self.integral
```

- Unlike models, controllers **do** remember things between calls, such as the integral. Each run gets a fresh object.
- Parameters use the same `ParamsBase` system as models, instead of the separate `Param` class sketched in the roadmap. That gives one way to declare ranges, files and later sliders.
- A controller can expose internals (P, I and D terms) through `telemetry()`, and they are recorded for plotting.

**What the controller may see [S2-D2].** `ctx` carries `t`, `dt`, `setpoint`, `measured`, `setpoint_at(future_time)`, and `signals` for extra real sensors such as tote air. It never carries the true water or plate temperature. The rule is that anything in `ctx` must also be available on the ESP32. Looking ahead at the setpoint passes, because the board can hold the whole recipe. It lets a later controller start easing off before a ramp begins.

**Shipped controllers:** `bang_bang` (with a hysteresis setting, where 0 means plain on/off), `firmware_pid`, and `constant_duty` for tests.

**`firmware_pid` [S2-D3]** copies `PIDController.hpp` line by line, including the slope window, separate rising and falling Kd, integral band and anti-windup rules. Defaults come from the firmware copy we have, and session 2's settings ship as a second parameter set. If you share the newer firmware, I'll use that as the default.

### 3.4 Actuators

- `averaged`: watts = duty × rated power, held until the next duty. Fast, and the default.
- `slow_pwm`: the real on/off switching with a free-running period, copied from `SlowPWM`. A new duty takes effect partway through a period, as on your board. An option latches the duty at the start of each period instead.

**No added delay in the averaged version [S2-D4].** The roadmap suggested giving it a delay of half a PWM period. That fits a PWM that waits for the next period, but yours doesn't wait. In the prototype (a 1 °C step at 50 °C) the added delay made the match slightly *worse*:

| PWM period | Largest gap between averaged and real switching | Same, with half-period delay |
|---|---|---|
| 2 s (yours) | 0.002 °C | 0.003 °C |
| 20 s | 0.021 °C | 0.023 °C |
| 60 s | 0.085 °C | 0.106 °C |

At 2 s the difference is about 30 times smaller than one sensor step (0.0625 °C), so averaging is safe. I'd keep the delay as a parameter with a default of 0.

### 3.5 Setpoints

**[S2-D5]** The roadmap puts all profiles in Stage 3. I'd bring forward three simple ones: `constant`, `step` and `ramp` (°C per hour). Slow cooling is the whole point of the project, so the first closed loop should be able to run a 0.5 °C/h ramp. Chained recipes, day/night room temperature and rate metrics stay in Stage 3.

### 3.6 Scenario and results

A `Scenario` is a frozen description of one run, saved as TOML:

```toml
[model]
name = "empirical_sopdt"
param_set = "session5_2026-12-21"

[controller]
name = "firmware_pid"
file = ""                 # or "controllers/my_pi.py"
[controller.params]
Kp = 0.05

[actuator]
name = "averaged"

[setpoint]
kind = "step"
from_C = 20
to_C = 50
at_s = 60

[initial]
mode = "rest"
T_room = 20

[sim]
t_end_s = 7200
```

- `simulate(scenario) -> SimResult`: same scenario in, same numbers out.
- `scenario.with_value("controller.params.Kp", 0.04)` returns a changed copy, which sweeps and sliders will use later.
- `validate(scenario)` reports every problem at once, before running.
- `SimResult` holds the time series (true and measured temperature, setpoint, duty, watts, controller internals, every model state) and an exact copy of the scenario.
- `scripts/run.py scenario.toml` runs it and saves the plot.

**Your own controllers** load from any `.py` file. Reloading on save waits for the GUI.

**`Session` waits [S2-D6].** The roadmap's stateful `Session` object, with undo and pinned results, only serves the GUI. I'd build it in Stage 7, when there is something to use it, and keep Stage 2 to `Scenario` and `simulate()`.

---

## 4. Tests that prove it works

| Test | What it proves |
|---|---|
| `constant_duty` through the closed loop equals `run_open_loop` | The new loop adds no errors of its own |
| `firmware_pid` fed session 2's temperatures reproduces its logged duty and P, I, D terms (duty RMS ≤ 0.003) | The Python copy matches the board |
| Same check on the P and D terms of session 4 | The match isn't specific to one set of gains |
| Closed loop on session 2: final temperature within 0.5 °C, RMS ≤ 0.5 °C after 10 min, room assumed 22 °C | The whole loop predicts a real run |
| Proportional-only control settles at the offset given by the formula | Signs, units and gains are right |
| PWM on-time over whole periods equals the duty; edges land at exact times | The switching model is exact |
| Rounding, conversion delay and seeded noise | The sensor does what it says |
| Every controller × actuator × sensor × model combination runs | The parts really are swappable |
| Scenario → TOML → scenario is identical, and gives identical results | Runs are reproducible |

The proportional-only test is a nice one from class: with loop gain *L* = Kp × 180 W × K, the steady error is the total rise wanted divided by (1 + *L*).

---

## 5. Milestones

| # | Contents | What you can try afterwards |
|---|---|---|
| M1 | Sensors, actuators, their registries | See a duty turned into relay switching |
| M2 | Controller interface, bang-bang, `firmware_pid`, check against session 2 | Feed a log to the PID and compare |
| M3 | Setpoints, closed-loop runner, `SimResult` | First closed-loop runs from Python |
| M4 | `Scenario`, TOML, validation, `scripts/run.py`, your own controller files | Write a controller and run it with one command |
| M5 | Session 2 prediction, heater-averaging study, docs | Read `docs/heater-averaging.md` and the updated architecture page |

**[S2-D7]** One pull request per milestone, like Stage 1.

**Speed:** the prototype runs about an hour of bath time in 0.2 s. A 3-day ramp should take roughly 15 s in plain Python. That's fine for now, and Stage 5 is where it gets fast.

---

## 6. Not in Stage 2

Recipes and metrics (Stage 3), fitting (Stage 4), sweeps, model families and speed (Stage 5), tuning and new controllers (Stage 6), GUI and `Session` (Stage 7). Sensor dropouts, manual mode and the safety latch are left out until we have the newer firmware.

---

## 7. Decisions

| # | Question | Recommendation |
|---|---|---|
| S2-D1 | When does the controller run? | At each sensor reading, every 0.82 s, with the reading 0.75 s old |
| S2-D2 | What may a controller see? | Time, setpoint, reading, future setpoint and any real extra sensors. Never the true temperatures |
| S2-D3 | Which firmware PID do we copy? | The newest one you can share. Otherwise the copy in the project files |
| S2-D4 | How is heater power simulated by default? | Averaged, with no added delay. This changes the roadmap |
| S2-D5 | Bring a simple cooling ramp into Stage 2? | Yes |
| S2-D6 | Build the GUI's `Session` object now? | No, in Stage 7 |
| S2-D7 | One pull request per milestone? | Yes |
