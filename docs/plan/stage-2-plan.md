# Stage 2 implementation plan: the closed loop

*Draft 2, 24 Dec 2026. **Status: approved by Tommy 24 Dec 2026, implemented.***
*Draft 2 records Tommy's decision that the controller picks **one duty per PWM period** (S2-D1), which also settles how the actuator works (S2-D4).*
*All five milestones are done (M1 to M4 are PRs 9 to 12). Two things differ from this plan: the run command is `bathsim run` instead of `scripts/run.py`, and averaging is safe up to a 5 s period, not 20 s (§3.4).*

*Read with the [roadmap](crystal-bath-simulator-roadmap.md) (§4 to §6, §8), [architecture](../architecture.md) and the [Stage 1 plan](stage-1-plan.md).*

Items tagged **[S2-Dn]** are decisions for Tommy, each with a recommendation. They are collected in §7. Where this plan differs from the roadmap, this plan wins, and the roadmap has an addendum under each affected stage.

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

**One duty per PWM period [S2-D1, decided by Tommy 24 Dec].** The controller runs once, at the start of each PWM period, and its duty holds for that whole period. Sensor readings keep arriving in between, but they don't change the heater until the next period starts. The current firmware re-reads the duty partway through a period; it will be updated to match this plan.

```
readings    r   r   r   r   r   r   r   r   r   r
periods     |-------- P --------|-------- P --------|
decision    D1                  D2
relay       ████████░░░░░░░░░░░░█████░░░░░░░░░░░░░░░
            on for D1·P         on for D2·P
```

At each period start, in this order:

1. The controller gets the newest finished reading and `dt` = one period, and returns a duty in [0, 1]. The loop clamps it and also records the unclamped value.
2. The actuator turns that duty into watts for the whole period: either a constant, or on then off.
3. Those watts go into the existing `DelayLine`, and the model advances to the next period. Time is split at every change, exactly as in Stage 1.

**In signals terms,** the PWM period is now the controller's sample time, and the averaged heater is a zero-order hold. That makes the whole loop a standard sampled-data system, which will be easier to analyze in Stage 6.

**The period becomes a design choice.** It sets both how often the relay switches and how often the controller can react. It is a scenario setting, with a default of 2 s to match the board today. In the prototype it mattered little up to 60 s (session 2's gains, heating from 22 °C to 50 °C):

| Period | 2 s | 10 s | 20 s | 60 s | 120 s |
|---|---|---|---|---|---|
| Peak temperature | 55.34 °C | 55.35 °C | 55.34 °C | 55.31 °C | 55.66 °C |
| Probe ripple within a period, at 13% duty | 0.00001 °C | 0.0003 °C | 0.001 °C | 0.011 °C | 0.044 °C |

This is one model and one set of gains. The full study is in [heater-averaging.md](../heater-averaging.md).

**Sensor timing.** A DS18B20 conversion takes 0.75 s, and the logs show a reading about every **0.82 s**. Each reading describes the probe when its conversion started. The fitted models' 10 s delay already contains that 0.75 s, so it is counted twice. That is minor next to 10 s, and a parameter turns it off. At power-up, the first period starts when the first reading is ready.

**Replaying old logs.** The existing logs came from firmware that decided at every reading. A `decide_on = "reading"` setting keeps that behavior available, only so the Python PID can be checked against those logs. The default is `"period"`.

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

**What the controller may see [S2-D2].** `ctx` carries `t`, `dt`, `setpoint`, `measured`, `setpoint_at(future_time)`, `readings` (every sensor reading since the last decision, with times), and `signals` for extra real sensors such as tote air. It never carries the true water or plate temperature. The rule is that anything in `ctx` must also be available on the ESP32. Looking ahead at the setpoint passes, because the board can hold the whole recipe. It lets a later controller start easing off before a ramp begins.

**Why pass all the readings?** With a 20 s period, about 24 readings arrive between decisions. The PID's slope is fitted over a 30 s window, so using only the newest reading would leave it 2 or 3 points. In the prototype's steady hold this made only a small difference, but it costs nothing. The firmware can do the same: store every reading, and compute the duty only at the period start.

**Shipped controllers:** `bang_bang` (with a hysteresis setting, where 0 means plain on/off), `firmware_pid`, and `constant_duty` for tests.

**`firmware_pid` [S2-D3]** has one deliberate change from the board today: it is called once per period (§3.1). Otherwise it copies `PIDController.hpp` line by line, including the slope window, separate rising and falling Kd, integral band and anti-windup rules. Defaults come from the firmware copy we have, and session 2's settings ship as a second parameter set. If you share the newer firmware, I'll use that as the default.

### 3.4 Actuators

Both hold one duty for the whole period:

- `averaged` (default): a steady duty × rated power for the period.
- `slow_pwm`: full power for the first duty × period seconds, then off.

They deliver exactly the same energy in every period, so they can only differ in *when* within the period it arrives.

**No added delay in the averaged version [S2-D4].** The roadmap suggested a delay of half a PWM period. It isn't needed: holding one value for the whole period already contains the wait for the next decision. The real relay puts its on-time at the *start* of the period, so if anything it acts slightly earlier than the average.

Largest gap in probe temperature between the two, in a 2-hour prototype run with a 1 °C step at 50 °C:

| Period | 2 s | 10 s | 20 s | 60 s | 120 s |
|---|---|---|---|---|---|
| Gap | 0.005 °C | 0.020 °C | 0.032 °C | 0.12 °C | 0.16 °C |

Up to 20 s the gap stays below one sensor step (0.0625 °C), so averaging is safe there. For longer periods, use `slow_pwm`.

> **Corrected in M5.** A 1 °C step is too easy a test. Over a full heat-up the gap reaches 0.58 °C at 20 s, so the limit is now 5 s. See [heater-averaging.md](../heater-averaging.md).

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
period_s = 2.0            # also how often the controller decides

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
| `firmware_pid` fed session 2's temperatures reproduces its logged duty and P, I, D terms (duty RMS ≤ 0.003), using `decide_on = "reading"` | The Python copy matches the board |
| Same check on the P and D terms of session 4 | The match isn't specific to one set of gains |
| Closed loop on session 2, also deciding at each reading: final temperature within 0.5 °C, RMS ≤ 0.5 °C after 10 min, room assumed 22 °C | The whole loop predicts a real run |
| Proportional-only control settles at the offset given by the formula | Signs, units and gains are right |
| The duty never changes inside a period, even when new readings arrive | The one-decision-per-period rule holds |
| `averaged` and `slow_pwm` deliver the same energy in every period; edges land at exact times | The switching model is exact |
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
| M5 | Session 2 prediction, study of PWM period and heater averaging, docs | Read `docs/heater-averaging.md` and the updated architecture page |

**[S2-D7]** One pull request per milestone, like Stage 1.

**Speed:** the prototype runs about an hour of bath time in 0.2 s. A 3-day ramp should take roughly 15 s in plain Python. That's fine for now, and Stage 5 is where it gets fast.

---

## 6. Not in Stage 2

Recipes and metrics (Stage 3), fitting (Stage 4), sweeps, model families and speed (Stage 5), tuning and new controllers (Stage 6), GUI and `Session` (Stage 7). Updating the board's firmware is a separate job. Sensor dropouts, manual mode and the safety latch are left out until we have the newer firmware.

---

## 7. Decisions

All approved by Tommy on 24 Dec 2026.

| # | Question | Recommendation |
|---|---|---|
| S2-D1 | When does the controller run? | **Decided:** once at the start of each PWM period, and the duty holds for the whole period |
| S2-D2 | What may a controller see? | Time, setpoint, all readings so far, future setpoint and any real extra sensors. Never the true temperatures |
| S2-D3 | Which firmware PID do we copy? | The newest one you can share. Otherwise the copy in the project files |
| S2-D4 | How is heater power simulated by default? | Averaged over each period, with no added delay. This changes the roadmap |
| S2-D5 | Bring a simple cooling ramp into Stage 2? | Yes |
| S2-D6 | Build the GUI's `Session` object now? | No, in Stage 7 |
| S2-D7 | One pull request per milestone? | Yes |
