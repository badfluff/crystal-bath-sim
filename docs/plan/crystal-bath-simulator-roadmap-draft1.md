# Crystal Bath Simulator: Plan and Roadmap

*Draft 1, 21 Dec 2026. Nothing here is implemented yet. Every item tagged **[D-x.y]** is a decision for Tommy to make; my recommendation is listed with each one.*

---

## 0. What we're building (one paragraph)

A Python simulator of the hot plate + beaker + sensor system that lets you plug in any controller, run it against any setpoint profile (a step, a hold, a multi-day cooling ramp), and see temperature vs. target over time. It should run in well under a second for short windows so you can tune constants with sliders, and it should be good enough that a controller tuned in simulation behaves about the same on the real hardware. The core (physics, controller interface, profiles, run loop, metrics) is a plain Python library with no GUI dependency. A PyQt front end comes later and only calls into that library.

The single most important point in this plan: **a simulator is only as useful as its parameters.** So the roadmap puts a real open-loop step test and a parameter-fitting step early, not at the end. That one experiment also gets you the dead time you've been missing, and it gives you a model you can tune a PI controller against analytically (Section 5, Stage 6) instead of by trial and error.

---

## 1. Physics model (what the simulator actually solves)

Your energy-balance instinct is right. The refinement is that the **delay you're seeing almost certainly comes from heat having to pass through several thermal masses in series**, not from the water alone. A single "water temperature" state can't produce a 30+ second lag; a chain of them can. So I recommend a small lumped model with three or so states:

```
            u(t)·P_max                    (heater power, on/off)
                │
                ▼
   ┌───────────────────────┐   R_pw   ┌───────────────────────┐   τ_s   ┌──────────────┐
   │ Plate  T_p,  C_p      │ ───────► │ Water  T_w,  C_w      │ ──────► │ Sensor  T_s  │ ──► quantize/noise ──► controller
   └───────────────────────┘          └───────────────────────┘         └──────────────┘
        │ loss to air                     │ losses to room
        ▼                                 ▼
      T_amb                   convection + radiation + EVAPORATION
```

Equations (all temperatures in °C, C in J/K, R in K/W):

```
C_p · dT_p/dt = u(t)·η·P_max − (T_p − T_w)/R_pw − (T_p − T_amb)/R_pa
C_w · dT_w/dt = (T_p − T_w)/R_pw − Q_loss(T_w, T_amb)
τ_s · dT_s/dt = T_w − T_s
```

- **η** is the fraction of the 180 W that reaches the plate/water (start at 1.0, fit later).
- **Q_loss** is the sum of three terms. This is where your "roughly exponential" intuition comes from:
  - Convection from the beaker walls and surface: about linear in (T_w − T_amb).
  - Radiation: proportional to (T_w⁴ − T_amb⁴) in kelvin. Small, but easy to include.
  - **Evaporation** from the open surface: driven by water vapor pressure, which grows roughly exponentially with temperature (Clausius–Clapeyron). At 60 °C this is likely the biggest loss term for an open beaker, and near room temperature it's almost nothing. That's the exponential shape you predicted.
- **Sensor**: the DS18B20 in a steel probe has its own lag (seconds to tens of seconds), quantizes to 0.0625 °C at 12-bit resolution, and takes about 750 ms per conversion. All three effects belong in the model because they're exactly what makes a derivative term noisy and a controller twitchy.
- **Optional pure dead time θ** (a delay buffer) if the fitted three-state model still can't match the real lag.

Back-of-envelope sanity check: heating 1 kg of water from 20 to 60 °C at 180 W with no losses takes 4186 × 40 / 180 ≈ 930 s ≈ 15.5 min. Your observed 5–10 min means either the true heater power is higher, the water volume was lower, or my numbers are off. The step test in Stage 4 settles that.

**One consequence for the cooling ramp (good news):** an open 1 L beaker at 50–60 °C probably loses tens of watts, which would cool it far faster than 0.5–1 °C/hour on its own. So during the slow cool-down the heater is always partly on, and the controller is simply tracking a moving setpoint with a heater that can always "cool" by backing off. The hard part comes near the end of the ramp: as the bath approaches room temperature, losses shrink, the heater idles, and room temperature swings (day/night, HVAC) become the main disturbance. The model therefore treats **ambient temperature as its own time profile**, not a constant.

> **[D-1.1] How many states for v0?**
> Options: (a) water only, 1 state; (b) plate + water, 2 states; (c) plate + water + sensor, 3 states, with optional dead time.
> **Recommendation: (c).** It costs nothing extra computationally, and it's the simplest model that can show the lag that broke your PID.
>
> **[D-1.2] Is the beaker covered?** This changes the evaporation term a lot. It also matters for the crystals: evaporation raises concentration, which shifts saturation. (Question for you, see Section 7.)
>
> **[D-1.3] Model water loss and concentration change over multi-day runs?** Recommendation: not in v0. Leave a hook in the state vector so it can be added later.

---

## 2. Architecture

### 2.1 Block view

The simulator is a **hybrid system**: a continuous-time plant driven by a discrete-time controller through an on/off actuator. Keeping these as separate blocks with narrow interfaces is what lets you swap any piece.

```
 Profile(t) ──setpoint──┐
                        ▼
 Sensor model ──meas──► Controller.update(t, setpoint, measured, dt) ──u∈[0,1]──► Actuator (PWM window) ──on/off──► Plant ODE
      ▲                                                                                                                │
      └──────────────────────────────────────── T_w (true) ◄─────────────────────────────────────────────────────────────┘
 Ambient(t) ─────────────────────────────────────────────────────────────────────────────────────────────────────────►┘
```

- **Plant**: pure function `rhs(state, heater_on, T_amb, params) -> dstate`. It knows nothing about controllers.
- **Actuator**: turns a duty-cycle command into on/off edges. Your 20 s windowed PWM is one implementation. "Controller outputs on/off directly" (bang-bang) is another. Because this is its own block, you can test the same controller with 5 s vs 20 s windows. That matters, because a 20 s window adds up to about 20 s of extra lag.
- **Sensor**: lag, quantization, noise, sample period.
- **Controller**: the only thing you'll edit often. It's a stateful object, explained below.
- **Run loop** (`simulate(...)`): steps everything and returns a `SimResult` with arrays for `t, T_plate, T_water, T_sensor, measured, setpoint, u_cmd, heater_on, T_amb`.
- **Metrics**: computes overshoot, settling time, RMS and max tracking error, and so on from a `SimResult`.
- **Front ends**: CLI scripts and notebooks first, then the Qt GUI. They only call `simulate()` and read `SimResult`.

### 2.2 Controller interface

You described the controller as roughly `f(target, current) -> power`. I'd keep that spirit but make it a small class, because PI/PID controllers need memory (integral, previous measurement) and the GUI needs to discover which constants to show as sliders:

```python
from bathsim import Controller, Param


class PIWithBand(Controller):
    # Declared params become sliders in the GUI and keys in config files
    Kp = Param(0.08, min=0.0, max=1.0)
    Ki = Param(0.0005, min=0.0, max=0.01, log=True)
    band = Param(2.0, min=0.0, max=10.0, unit="°C")

    def reset(self):
        self.integral = 0.0

    def update(self, t, setpoint, measured, dt) -> float:
        err = setpoint - measured
        if abs(err) < self.band:
            self.integral += err * dt
        u = self.Kp * err + self.Ki * self.integral
        return min(max(u, 0.0), 1.0)
```

The simulator clamps the output to [0, 1] regardless, and it records the unclamped value too so you can see saturation.

> **[D-2.1] What does the controller get to see?**
> Minimum: `t, setpoint, measured, dt`. Possible extras: (a) the **setpoint's slope or future values** (lets you add feedforward on ramps, which is a big deal for the cooling phase); (b) the previous actuator output; (c) ambient temperature (realistic only if you add a second sensor).
> **Recommendation:** pass a small `ctx` object that has `t, dt, setpoint, measured`, plus `ctx.profile` for optional lookahead. Treat "truth" values like the plate temperature as **off limits**, so nothing works in sim that couldn't work on hardware.
>
> **[D-2.2] How are controller scripts loaded?**
> Options: (a) plain `.py` files in a `controllers/` folder, discovered and hot-reloaded with `importlib`; (b) an embedded mini-language; (c) controllers written only as functions.
> **Recommendation: (a).** It's real Python, gives you full editor support, and the GUI can reload a file when you save it.
>
> **[D-2.3] Controller sample period on hardware.** What rate does the ESP32 run its loop at (1 s? once per 20 s window?) The sim should match it, so I need the real number.

### 2.3 Setpoint and ambient profiles

Profiles are callables `T(t)` that you can compose from building blocks, and you can always drop in an arbitrary Python function:

```python
profile = (
    Profile.start(20)
    .step_to(60)  # instant
    .hold(hours=2)
    .ramp_to(30, rate=-0.5)  # °C per hour
    .hold(hours=6)
)
# or: Profile.piecewise([(0, 20), (600, 60), (7800, 60), ...])
# or: Profile.function(lambda t: 60 - 0.5 * t / 3600)
```

They also expose `slope(t)` (for feedforward) and their total duration (to set the default sim window). Ambient temperature uses the same classes, so a sine wave for a day/night swing is one line.

> **[D-2.4] Do profiles need to be saved and loaded from files** (so a "recipe" for a given salt can be reused)? Recommendation: yes, as a simple list of segments in the same config file format as the physical parameters.

### 2.4 Package layout (proposed)

```
bathsim/
  core/
    params.py        # dataclasses: PlantParams, SensorParams, ActuatorParams, SimConfig
    plant.py         # rhs() + loss models
    integrators.py   # fixed-step RK4, segment integrator, (later) compiled versions
    sensor.py
    actuator.py      # WindowPWM, DirectOnOff
    profiles.py
    controller.py    # Controller base class, Param descriptor, loader/hot-reload
    simulate.py      # run loop -> SimResult
    metrics.py
    sysid.py         # fit params to real logged data (Stage 4)
    io.py            # load/save configs, results, real-data CSV logs
  controllers/       # user scripts: bang_bang.py, pid.py, pi_ff.py, ...
  configs/           # default.toml, recipes/*.toml
  scripts/           # CLI: run one sim, sweep params, fit data
  gui/               # PyQt app; imports bathsim.core and nothing reaches back
  tests/
```

The hard rule: **`core/` never imports Qt or matplotlib.** That rule is what keeps the backend and front end truly separate.

---

## 3. Big overarching decisions (please answer these first)

### O1. Numerical engine: how do we make the simulation fast?

Some context first. This plant is small (3 states) and only mildly stiff, so the expensive part isn't the math. It's **Python call overhead**: a 3-day run at a 1 s controller period is about 260,000 controller calls, and potentially millions of plant steps. Also, the heater input is *discontinuous* (on/off edges), which hurts adaptive ODE solvers unless you restart them at every edge.

| Option | How it works | Speed (3-day run, rough) | Flexibility | Notes |
|---|---|---|---|---|
| **A. Pure Python + hand-written RK4** | Loop in Python | ~5–30 s | Max | Simplest. Fine for short windows, too slow for sliders on long runs. |
| **B. SciPy `solve_ivp`** (RK45 / LSODA) | Adaptive solver; integrate each constant-input segment separately | ~2–20 s | High | Accurate, but each on/off edge restarts the solver. Overhead adds up over thousands of edges. Great as a **reference solution** for checking A/C/D. |
| **C. Fully compiled with Numba** (plant + actuator + controller all `@njit`) | Whole loop compiled to machine code | ~5–50 ms | Lower: controllers must be written in Numba's Python subset (no arbitrary objects or libraries) | Fastest, but the restriction hurts the "drop in any controller" goal. |
| **D. Hybrid: compiled plant, Python controller** (recommended) | Numba-compiled function advances the plant over one controller period (handling PWM edges exactly); the Python controller is called once per period | ~0.2–1 s for 3 days; **~10 ms for a 2-hour window** | Max (controllers stay plain Python) | Best fit. Optionally add C later as a "turbo mode" for big parameter sweeps of controllers that happen to be Numba-compatible. |
| E. JAX + Diffrax | Compiled and differentiable | Fast after compile | Medium | Lets you tune constants by gradient descent. Heavy dependency, steep learning curve. Overkill for v1. |
| F. Julia via diffeqpy, or C++ extension | Native solver | Fast | Low | Too much toolchain for this size of problem. |

Two more points:
- Because the plant is nearly linear and the input is constant between edges, there's an elegant alternative integrator: **exact zero-order-hold discretization** (`x[k+1] = A_d x[k] + B_d u[k]`, using the matrix exponential), with the nonlinear evaporation term treated as a slowly varying correction. It ties directly to your signals and systems course. I'd add it as a second integrator in Stage 5 and compare it to RK4.
- **python-control** (the `control` package) is worth installing alongside, not as the simulator, but for **analysis**: linearize the plant, get a transfer function, draw Bode and root-locus plots, and check the stability margins of your PI gains.

**Recommendation:** Start Stage 1 with **A (plain NumPy RK4) behind a swappable integrator interface**, validate it against **B (SciPy)**, then move the plant step to **D (Numba)** in Stage 5 once the model is stable. Numba is actively maintained (0.6x releases through 2026) and has a `NUMBA_DISABLE_JIT` switch, so you can always debug the same code in plain Python.

> **[O1] Approve plan A → validate with B → speed up with D?** Or would you rather go straight to D, or explore E for the learning value?

### O2. GUI stack

- **Qt binding:** PyQt6 and PySide6 are near-identical APIs. PySide6 is the official Qt for Python with an LGPL license; PyQt6 is GPL/commercial. For a personal project either works. If you might ever share or sell this, PySide6 is the safer default. I can also code against **qtpy** so the choice stays swappable.
- **Plotting inside Qt:** **pyqtgraph** (fast, built for real-time interactive plots, supports PyQt6 and PySide6, actively released) or embedded matplotlib (prettier static plots, but slow to redraw while dragging a slider).

> **[O2] Recommendation:** PySide6 (or PyQt6, if you have a strong preference) + **pyqtgraph** for the live GUI, and matplotlib for saved figures and reports from scripts.

### O3. Where does the controller code ultimately run, and can sim and hardware share it?

This is the decision with the biggest long-term payoff. **What does your ESP32 firmware use today: Arduino/C++, ESP-IDF, or MicroPython?**
- If **MicroPython**: the controller file you tune in the simulator could be *literally the same file* that runs on the ESP32, as long as it sticks to a small subset of Python (floats, no NumPy). I'd design the `Controller` base class to stay MicroPython-compatible.
- If **C++**: we keep the Python controllers simple and write a matching C++ version. Optionally we add a test that feeds both the same input sequence and checks that the outputs match.

> **[O3]** Tell me the firmware language, and whether you'd consider switching to MicroPython for this.

### O4. Tooling and where the code lives

- Python version and environment manager. Recommendation: Python 3.12+ with **uv** (fast, one lock file). conda also works if you already use it.
- Config format. Recommendation: **TOML** (readable, comment-friendly, `tomllib` is in the standard library) for physical params, sim settings, and profile recipes.
- Tests: **pytest** from day one, especially the physics validation tests in Stage 1.
- **Repository:** this project has no repo yet. Should I create a private GitHub repo for this, or would you rather the code live in a folder on your computer (I can work directly in a local folder)?

> **[O4]** Approve uv + TOML + pytest? And where should the code live?

---

## 4. Roadmap (stages)

Each stage ends with something you can run and look at. The backend comes first; the GUI is Stage 7.

### Stage 0: Project skeleton (short)
- Repo, `pyproject.toml`, uv environment, pytest, a linter/formatter (ruff), package layout from §2.4.
- **Deliverable:** `pytest` passes on an empty test; `python -m bathsim --help` runs.
- **Decisions:** O4.

### Stage 1: Plant model + integrator, open loop
- `PlantParams` dataclass with placeholder values (180 W, 1 L water, guessed plate mass and thermal resistances, guessed loss coefficients).
- `rhs()` for the 3-state model with convection, radiation, and evaporation losses.
- Fixed-step RK4 integrator behind an `Integrator` interface; a SciPy reference integrator.
- **Validation tests** (this is how we earn "good stability and convergence"):
  - With losses turned off and the heater on, energy in must equal the stored energy change (to within tolerance).
  - With only linear losses, the 1-state case must match the analytic exponential solution.
  - Halving `dt` must change results by less than a set tolerance (convergence order check).
  - RK4 must match SciPy `solve_ivp` at tight tolerances.
  - Heater off must decay to ambient and never go below it.
- **Deliverable:** a script that plots open-loop heating at 100% power, then cooling, with all three temperatures shown.
- **Decisions:** D-1.1, D-1.2, D-1.3; **[D-S1.1]** default plant step size (recommendation: 0.1–0.25 s, and the step tests confirm it's small enough).
- *You'll learn:* lumped thermal models are RC circuits (C = heat capacity, R = thermal resistance), and a chain of them is a higher-order low-pass filter. That's where your "delay" comes from.

### Stage 2: Closed loop: controller, actuator, sensor, run loop
- `Controller` base class + `Param` descriptor + file loader.
- `WindowPWM` actuator (configurable window, default 20 s) and `DirectOnOff`.
- Sensor model: lag, 0.0625 °C quantization, optional Gaussian noise, sample period.
- `simulate(plant_params, controller, profile, ambient, sim_config) -> SimResult`.
- Starter controllers: bang-bang, bang-bang with hysteresis, your naive PID (to reproduce your real-world problems in sim, which is a good first sanity check).
- **Deliverable:** `scripts/run.py --controller controllers/pid.py --config configs/default.toml` produces a plot of temperature vs. target, plus heater duty and on/off state underneath.
- **Decisions:** D-2.1, D-2.2, D-2.3; **[D-S2.1]** should the PWM window restart each time the controller updates, or run on its own clock? (This must match the firmware, so tell me how yours works.)

### Stage 3: Profiles + metrics + saving results
- Profile building blocks (step, hold, ramp-by-rate, piecewise, arbitrary function), `slope(t)`, durations, loading from TOML.
- Ambient profiles (constant, sine day/night swing, from a logged CSV).
- `metrics.py`: overshoot, rise time, settling time (into ±0.5 °C), steady-state RMS and peak-to-peak error, **max tracking error during ramps**, **count of temperature reversals during a cooling ramp**, heater duty statistics.
- Save and load `SimResult` (CSV for simplicity, or `.npz`/Parquet for speed).
- **Deliverable:** run a full recipe (heat → hold → 3-day ramp) and get a plot plus a metrics table.
- **Decisions:** D-2.4; **[D-S3.1]** which metrics define "good" for crystal growing (see Q2 in §7).

### Stage 4: Real data + system identification (whenever your data is ready)
This is the stage that makes everything else trustworthy. You mentioned you're about to collect data; here's the experiment I'd suggest so it does double duty:
1. Start with the bath at room temperature, the stirrer on at a fixed speed, a known water volume, and the beaker lid state as it will be during real runs.
2. Log the sensor at 1 Hz (or as fast as the DS18B20 allows) with timestamps **and the heater on/off state**.
3. Apply **100% heat until about 60–70 °C, then turn the heater off** and keep logging until it has clearly cooled (an hour or more).
4. Optional but valuable: hold some fixed duty cycles (for example 30%, 50%) until the temperature levels off. Each plateau directly measures the loss at that temperature.
5. Optional: a few short pulses (10–30 s on) from steady state. They show the dead time very clearly.

Then in code:
- `sysid.py` loads the log and fits the plant parameters (η, C_p, R_pw, loss coefficients, τ_s, θ) by replaying the real heater sequence through the simulator and minimizing error with `scipy.optimize.least_squares`.
- Also fit a simple **first-order-plus-dead-time (FOPDT)** model (gain K, time constant τ, dead time θ), which is what classic tuning rules use.
- **Deliverable:** an overlay plot of measured vs. simulated temperature, fitted parameters with uncertainties, saved to `configs/fitted_<date>.toml`.
- **Decisions:** **[D-S4.1]** which parameters to fit vs. measure directly (for example, weighing the water is better than fitting its mass). **[D-S4.2]** how to log data from the ESP32 (serial to a laptop CSV? Wi-Fi?).

### Stage 5: Speed + batch runs
- Profile the simulator. Move the plant-step function to Numba (option D). Add the exact-discretization integrator as an alternative.
- Performance targets: **under 50 ms for a 2-hour window, under 1 s for a 3-day run** on your laptop.
- Output decimation, so a 3-day result doesn't send millions of points to a plot.
- Parameter sweeps and grid search over controller constants, run in parallel across CPU cores (`concurrent.futures`), producing heatmaps of a metric vs. two gains.
- Robustness runs: repeat with plant parameters perturbed by ±20% (because the model will never be exact, and your controller shouldn't depend on it being exact).
- **Deliverable:** `scripts/sweep.py` produces a heatmap of settling time and overshoot vs. Kp and Ki.
- **Decisions:** O1 (confirm), **[D-S5.1]** whether a fully compiled "turbo" path (option C) is worth adding.

### Stage 6: Control-design exploration (the learning core)
Use the simulator to work through controllers in increasing sophistication, comparing them on the same metrics. Suggested order:
1. **Bang-bang with hysteresis.** Quantify how big the oscillation gets with your lag, at steady state and during a ramp. This answers your open question about whether bang-bang is good enough at steady state.
2. **P only.** See steady-state error appear and understand why.
3. **PI tuned from the FOPDT model** using a model-based rule (**SIMC / lambda tuning**), instead of guess-and-check. One formula gives Kp and Ti from K, τ, θ and a single knob for aggressiveness. This directly fixes your "tuning is tedious" problem.
4. **Anti-windup done properly.** Compare clamping, conditional integration (your band idea), and back-calculation, on a big step.
5. **Feedforward.** From the fitted loss model you know roughly what power holds any temperature: `u_ff(T) ≈ Q_loss(T)/P_max`, plus `C·dT_set/dt / P_max` on ramps. Then the PI only corrects small errors, so windup mostly disappears. **I expect this to be the biggest single win for the slow cooling ramp.**
6. **PID with derivative on measurement and filtering**, to see whether D helps at all given sensor quantization.
7. **Mode switching.** Full power during warm-up until within X °C, then hand over to PI+FF with a pre-loaded integral (bumpless transfer). This is how real lab baths do it.
8. Stretch goals: Smith predictor for dead time, gain scheduling vs. temperature, a simple MPC.

Alongside: linearize the plant, use python-control to plot Bode and root-locus with your gains, and check that phase margin predicts the overshoot you see in sim.
- **Deliverable:** a short write-up/notebook comparing controllers, plus a recommended controller and constants to try on hardware.
- **Decisions:** **[D-S6.1]** which controller(s) to carry to hardware.

### Stage 7: GUI (PyQt/PySide + pyqtgraph)
- Main window: temperature vs. target plot on top, heater duty/on-off below, linked time axes.
- Side panel auto-generated from the controller's `Param` declarations (sliders + numeric boxes, log scale where declared), plus panels for plant params, initial conditions, sim window, and profile editor.
- Re-simulates on every change in a **background worker thread**, so the window never freezes; if a newer change arrives, the stale run is discarded. Live metrics table.
- Overlay mode: pin a previous run as a ghost trace to compare against.
- Load a real data log and overlay it on the sim.
- Hot-reload the controller file when you save it in your editor.
- **Deliverable:** `python -m bathsim.gui`.
- **Decisions:** O2, **[D-S7.1]** layout and must-have panels for v1 (I'll sketch a mockup before building).

### Stage 8: Bridge back to hardware
- Port the chosen controller to the ESP32 (or reuse it directly if MicroPython, per O3).
- Firmware logs (time, measured temperature, setpoint, u, heater state) in the same CSV format the simulator reads, so every real run can be overlaid on its simulated twin and fed back into Stage 4 to refine the model.
- Optional: "replay" tests, where a logged sensor sequence is fed to both the Python and firmware controllers and their outputs are checked against each other.
- **Decisions:** O3, D-S4.2.

### Suggested order and rough effort

| Stage | Depends on | Rough size |
|---|---|---|
| 0 Skeleton | O4 | small |
| 1 Plant + validation | 0 | medium |
| 2 Closed loop | 1 | medium |
| 3 Profiles + metrics | 2 | small–medium |
| 4 System ID | 1–2 + your data | medium (can run in parallel with 3 and 5) |
| 5 Speed + sweeps | 2–3 | medium |
| 6 Control design | 3, ideally 4 | open-ended (the fun part) |
| 7 GUI | 3, 5 | medium–large |
| 8 Hardware bridge | 6, O3 | medium |

---

## 5. Design principles we'll hold to

1. **Core has no UI.** `bathsim.core` runs headless; the GUI and scripts are thin clients.
2. **Controller sees only what hardware sees.** Measured temperature, setpoint (plus optional profile lookahead), time. No peeking at the true water or plate temperatures.
3. **Every physical number lives in config**, with units in the name or comment, never hard-coded.
4. **Deterministic runs.** Sensor noise uses a seeded random generator, so a run can be reproduced exactly.
5. **Validated before trusted.** Physics tests (Stage 1) run on every change.
6. **Sim and real data share one format**, so overlaying them is always one call.

---

## 6. Risks and things to watch

- **Model mismatch.** Mitigated by Stage 4, the robustness sweeps in Stage 5, and preferring controllers that degrade gracefully.
- **Stirring matters.** Without good mixing the "single water temperature" assumption breaks, and the sensor location starts to matter. Keep the stirrer speed fixed and note it in each run's log.
- **The end of the ramp near room temperature** is where control authority disappears (heater idle, ambient drift dominates). The sim will show how close to room temperature you can usefully ramp.
- **Evaporation over days** changes volume and concentration. Not modeled in v0; a lid helps both physics and crystals.
- **The 20 s PWM window adds lag.** The sim will tell us whether a shorter window (SSRs don't wear out) noticeably improves tracking.

---

## 7. Clarifying questions for you

1. **Beaker covered or open** during real runs? Any insulation around it?
2. **What does "good" mean for crystal quality?** My guess is that **smoothness** (no temperature reversals, small ripple) matters more than absolute accuracy, because brief warming re-dissolves the crystal surface. Is ±0.5 °C absolute the real requirement, or is ripple what matters?
3. **Firmware language on the ESP32** (Arduino C++, ESP-IDF, MicroPython)? (O3)
4. **Controller loop rate and PWM timing** on the ESP32 today. Does the 20 s window restart when the duty command changes? (D-2.3, D-S2.1)
5. **Where is the sensor** (depth, distance from the beaker wall/bottom), and is it the stainless waterproof probe version?
6. **Typical target temperatures and ramp end points** (for example 60 → 30 °C)? What's your room temperature range?
7. **How will you log data** from the hardware for the step test (serial to laptop, SD card, Wi-Fi)?
8. **Where should the code live**: a new private GitHub repo, or a folder on your computer? (O4)
9. Do you want the roadmap to include **notebooks/write-ups as learning artifacts** (for example, a derivation of the model, or a tuning-rule walkthrough), or keep it code-only?

---

## 8. Immediate next steps

1. You answer O1–O4 and as many §7 questions as you can.
2. I build Stage 0 + Stage 1 (plant model with validation tests and an open-loop plot).
3. In parallel, you run the step test from Stage 4, so real parameters are ready by the time the closed loop works.
