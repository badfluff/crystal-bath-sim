# Stage 3 implementation plan: recipes, metrics and Session

*25 Dec 2026. **Status: approved by Tommy 25 Dec 2026, implemented.***
*All five milestones are done (PRs 15 to 19). Beyond the plan, there is a `bathsim settings` command, and `Session.choose()` swaps any block.*

*Read with the [roadmap](crystal-bath-simulator-roadmap.md) (§5, and Stages 3 to 3c in §8), [architecture](../architecture.md) and the [Stage 2 plan](stage-2-plan.md).*

Items tagged **[S3-Dn]** are decisions for Tommy, each with a recommendation. They are collected in §8. Where this plan differs from the roadmap, this plan wins, and the roadmap has an addendum under each affected stage.

---

## 1. Goal

Stage 2 runs one controller against one simple target. Stage 3 adds the three things still missing from the backend:

1. **Recipes:** a whole crystal-growing run (heat, hold, cool for days) in one scenario file, with a room temperature that can change.
2. **Metrics:** numbers that say how smooth the cooling was, so that two controllers can be compared without judging plots by eye.
3. **Session:** the object a front end talks to. It holds the current scenario, runs it in the background, and handles undo and pinned results.

**When Stage 3 is done you can** write a multi-day recipe in TOML, run it with one command, and get a plot plus a table of scores for each phase. A front end can then be built without changing the backend.

**The C++ engine (Stage 3b) comes straight after,** so each part below is designed to keep the C++ side small. §6 lists what crosses over.

---

## 2. What I checked before writing this

I ran a 12-hour recipe through the existing simulator: go to 55 °C and stay for 3 h, cool at 0.5 °C/h for 8 h, hold for 1 h, in a 20.6 °C room. I used four controllers on three models (`empirical_sopdt`, `empirical_fopdt`, `theoretical_4node`) and tried several ways of scoring them. The scripts were throwaway and are not in the repo.

**The metrics separate good controllers from bad ones.** Each number is the worst of the three models, over the 8 h cooling ramp, using the true probe temperature:

| Controller | Rate error, 10 min window (RMS) | Rate error, 60 min window (RMS) | Ripple, peak to peak | Reversals |
|---|---|---|---|---|
| Firmware PID, Ki lowered to 0.00002 | **0.09 °C/h** | 0.02 °C/h | 0.19 °C | 0 |
| Firmware PID, default gains (Ki 0.0003) | 1.15 °C/h | 0.09 °C/h | 0.96 °C | 5 |
| Firmware PID, session 2 gains | 11.5 °C/h | 0.36 °C/h | 2.73 °C | 23 |
| Bang-bang, 0.5 °C hysteresis | 17.5 °C/h | 0.64 °C/h | 4.75 °C | 33 |

The commanded rate is only 0.5 °C/h. With the default gains, the bath is still swinging from the heat-up when the ramp begins, so its rate is off by more than the rate itself.

**A 60-minute window hides oscillation.** Session 2's gains swing the bath by nearly 3 °C, yet on `empirical_sopdt` they score 0.09 °C/h over 60 minutes, because the ups and downs cancel. The 10-minute window shows 11.5 °C/h for the same run.

**The start of a ramp needs its own number.** With the lowered Ki, the worst 10-minute rate error is 0.51 °C/h, but after the first hour it is only 0.07 °C/h. The bath needs time to start following the slope.

**The sensor limits what can be scored on real hardware.** I passed a perfect 0.5 °C/h ramp through the simulated DS18B20 and scored what came out:

| Window | Rate error caused by the sensor alone (RMS / worst) |
|---|---|
| 10 min | 0.04 / 0.08 °C/h |
| 20 min | 0.02 / 0.03 °C/h |
| 60 min | 0.003 / 0.008 °C/h |

The best controller above is already close to the 10-minute limit. In a real log, 10-minute scores that differ by less than about 0.1 °C/h can't be told apart.

**Reversals can't be counted on raw readings.** One sensor step is 0.0625 °C, so a reading flickering between two steps looks like the bath warming up. With 0.02 °C of noise added, a perfect 10-hour ramp showed 469 false reversals, even with the threshold at 0.1 °C. After a 1-minute average there were none, even at 0.05 °C noise and a 0.05 °C threshold.

**Probe and water give the same scores.** On `theoretical_4node`, the only one of the three with a separate water temperature, the rate errors agree to within about 2%.

---

## 3. Recipes

### 3.1 Three building blocks

```toml
[setpoint]
kind = "recipe"

[[setpoint.segments]]
kind = "step"           # jump to a temperature and stay there
to_C = 55
duration_h = 3          # includes the time the bath needs to heat up

[[setpoint.segments]]
kind = "ramp"           # move at a steady rate
to_C = 35
rate_C_per_h = 0.5      # always positive; to_C gives the direction

[[setpoint.segments]]
kind = "hold"           # stay at the current target
duration_h = 6

[sim]
record_dt_s = 10        # t_end_s left out: run until the recipe ends
```

- The first segment must be a `step`, which gives the recipe its starting temperature. After the last segment the target stays where it is.
- `sim.t_end_s` becomes optional. Without it, the run ends when the recipe does, so lengthening a ramp doesn't mean editing a second number. Targets with no natural end, such as `constant`, still need it.
- Any value can be addressed by position, counting from 0: `--set setpoint.segments[1].rate_C_per_h=1.0`. Sliders use the same paths.
- `constant`, `step` and `ramp` as whole targets keep working, and existing scenario files don't change.

**Recipes follow the clock [S3-D1].** The ramp starts at 3 h whether or not the bath has settled. The alternative is a "wait until within 0.2 °C" segment. I recommend the clock:

- The full target is known in advance, so controllers can look ahead, and the run length is known.
- A wait would make the target depend on the bath, which adds state to the simulator, the C++ engine and the firmware.
- The metrics report when a `step` never settled, so a hold that is too short shows up. In the test above, the default gains needed 2.5 h to over 3 h to stay within 0.25 °C.

### 3.2 Everything becomes one table

Each target turns into a list of straight pieces: start time, start temperature, slope. The recipe above has three. The run loop reads only that list and never needs to know which kind of target made it.

- **For C++,** the engine needs one small lookup function in place of a class for each kind of target.
- **For the ESP32,** the same list is a natural way to load a recipe onto the board in Stage 8.

**No free-form functions [S3-D2].** The roadmap lists a "function" profile, meaning any Python function of time. It can't be saved in a TOML file or run in C++. A `points` target covers the need: a list of times and temperatures joined by straight lines, written in the file or read from a CSV column. Any curve can be exported to points.

### 3.3 Controllers also get the slope

`ctx.setpoint_rate` joins `ctx`, in °C per hour: −0.5 on the ramp above, and 0 during holds **[S3-D3]**. Feedforward in Stage 6 needs it, and working it out from `setpoint_at` goes wrong at corners. The board knows its own recipe, so this respects the rule that `ctx` holds only what the ESP32 could know. Adding it now matters because in C++ it is part of the header that every controller shares, and changing that header rebuilds all of them.

### 3.4 Room temperature

A new optional section **[S3-D4]**:

```toml
[room]
kind = "day_night"
mean_C = 20.6
swing_C = 2.0           # warmest minus coldest
warmest_at_h = 16       # hours after the run starts
```

Kinds are `constant`, `day_night` and `points` (typed in, or a column from a log). Without the section, the room stays at `initial.T_room` as it does today. With it, the starting room temperature comes from the room profile, and setting `initial.T_room` as well is an error, so that one fact never has two values.

The run loop already accepts a room temperature that changes in steps, so the profile becomes one step per minute. In a 24-hour check with a ±3 °C swing, that differed from 10-second steps by less than 0.00001 °C.

---

## 4. Metrics

### 4.1 One row per phase

Each recipe segment is a phase, scored separately, because "overshoot" means nothing on a ramp and "cooling rate" means nothing in a hold.

| Phase | Metrics |
|---|---|
| `step` | Overshoot, settling time, steady error (mean over the last quarter of the phase) |
| `hold` | Steady error, ripple, mean error |
| `ramp` | Rate error, ripple, reversals, mean error |
| All | RMS error, mean duty, share of time at 0% and at 100% duty |

The time at 0% duty matters on a cooling ramp. The bath can only cool by itself, so a heater that is mostly off means the recipe asks for more than the bath can do. For example, `empirical_sopdt` with the heater off cools at about 5 °C/h near 30 °C, but only 0.2 °C/h near 21 °C in a 20.6 °C room.

### 4.2 Definitions

- **Rate error.** Fit a straight line to the temperature in a sliding window, and subtract the commanded rate. Windows stay entirely inside the phase. Reported as RMS and worst case.
- **Windows [S3-D5]:** 10 minutes as the main score, with 60 minutes beside it. 10 minutes shows whether cooling is smooth, and 60 minutes shows whether the overall rate is right.
- **Start of the ramp:** the worst case is given twice, for the whole ramp and after its first hour.
- **Ripple:** remove the best straight line from (temperature − target) over the phase, then report RMS and peak to peak. A constant lag or slow drift is not ripple.
- **Reversal [S3-D6]:** on a cooling ramp, the temperature climbs more than **0.05 °C** above its lowest point so far. It must fall by 0.05 °C again before another one counts. The largest climb is reported too. On a heating ramp the directions swap.
- **Settling time:** when the temperature enters **±0.25 °C** of the target (four sensor steps) and stays there until the phase ends. If it never does, the table says "not settled".

All of these are arguments with defaults, so none is fixed in the code.

### 4.3 Which temperature

Each metric is computed twice **[S3-D7]**:

- **True:** the model's exact probe temperature. This is the score for comparing controllers. The roadmap says water temperature, but the data-driven models don't have one, and §2 shows it makes no practical difference.
- **Measured:** the sensor's readings, averaged over 1 minute before reversals are counted. This is the score a real log can be compared with.

The functions take plain arrays, so the same code can score a hardware log.

### 4.4 Where they show up

`compute_metrics(result)` returns the table, `result.metrics()` is a shortcut, and `compare({"a": r1, "b": r2})` puts runs side by side. `bathsim run` prints the table and saves it as a CSV next to the plot.

**Cost** (as built): scoring a 3-day run recorded every second takes about 0.2 s for both signals, and more than half of that is the raw readings. Recording every 10 s gives the same rate error to within 0.01%.

---

## 5. Session

`Session` is for front ends. Scripts and sweeps keep calling `simulate()` directly, and `Session` calls it too, so there is one way to run a simulation.

```python
s = api.Session(api.load_scenario("configs/scenarios/grow_3day.toml"))
s.on_change(print)                              # told about every event

s.set_value("controller.params.Kp", 0.04)       # change anything, by path
s.choose_model("theoretical_4node")             # also resets the model's parameters
s.choose_controller("my_pi", file="controllers/my_pi.py")
s.issues                                        # problems with the current scenario

s.run()                                         # wait for the result, or:
s.run_async()                                   # in the background
s.cancel()
s.result                                        # newest finished result
s.is_current                                    # does it match the current scenario?

s.pin("baseline"); s.unpin("baseline"); s.pinned
s.undo(); s.redo()
s.save("tuned.toml")
```

### 5.1 Editing and undo

- **Impossible edits are refused,** such as an unknown section. **Bad values are kept and listed in `s.issues`,** and `run` refuses until they are fixed **[S3-D8]**. That lets you pass through an invalid state on the way to a valid one, like a form showing a field in red.
- Undo is cheap because scenarios never change in place: it is a list of earlier ones.
- **A slider drag is one undo step.** The front end wraps it in `s.begin_edit()` and `s.end_edit()`, which match the pressed and released events of a slider.

### 5.2 Background runs

Runs use a thread. Python lets only one thread compute at a time, but it switches quickly: with a simulation running, a main thread waking 60 times a second was delayed by about 5 ms (23 ms at worst). The C++ engine can release that lock and run fully alongside the window.

**What happens when a value changes during a run [S3-D9]:** the newest scenario waits its turn, replacing any that was already waiting. The current run may finish if it is less than 0.25 s old, and is cancelled otherwise.

- Fast runs (the C++ engine) always finish, so the plot updates while you drag.
- Slow runs (today's Python) are dropped quickly, so you don't wait for outdated results.

`simulate()` gains `progress` and `cancel` arguments for this.

### 5.3 Notifications

`on_change` listeners receive events: `scenario`, `run_started`, `progress`, `result`, `run_failed`, `cancelled` and `pins`. An exception inside your controller arrives as `run_failed` with its message and line number, and the session keeps working.

Events from a background run arrive on the background thread. `Session` contains no Qt code, so the window passes them on through a Qt signal, which is made for that. This goes in the docs with an example.

### 5.4 Editing a controller file

`s.reload_controller()` picks up an edited file. Watching for saves stays with the front end, as decided in roadmap 2.2.

A scenario stores only the file's *path*, so editing the file changes what the same scenario produces. Each result will therefore keep a copy of the controller's source. A pinned result can then always show the code that made it, and `is_current` notices when the file has changed.

### 5.5 Describing a scenario

`describe()` works on one parameter object today. A front end needs the whole scenario: every adjustable value with its path, unit, range, and description, including each recipe segment. Extending it is already in roadmap §5.1, and the Stage 3c sliders depend on it, so it belongs here.

---

## 6. What this means for the C++ engine

| Part | Stays in Python | Moves to C++ in Stage 3b |
|---|---|---|
| Recipes | Segments, TOML, checks | One lookup in a list of straight pieces |
| Room temperature | Profiles | The list of steps the loop already uses |
| `ctx.setpoint_rate` | – | One extra number in the shared controller header |
| Metrics | All of it | Nothing |
| Session | All of it | Nothing. The engine reads a cancel flag and reports progress |

M5 also adds a small set of **reference scenarios** that together use every block. Stage 3b runs them on both engines and compares the results.

---

## 7. Tests and milestones

| Test | What it proves |
|---|---|
| `constant`, `step` and `ramp` give identical results before and after the move to pieces | Nothing from Stage 2 changed |
| Recipe values at, just before and just after every corner | No off-by-one at segment edges |
| A `step` + `ramp` recipe equals the old `ramp` target | The two ways of writing it agree |
| Metrics on made-up signals with known answers (perfect ramp, ramp plus sine, one bump) | The definitions are implemented correctly |
| A perfect ramp through the sensor scores the values in §2, with zero reversals | Sensor effects aren't mistaken for bad control |
| Default gains score worse than lowered Ki on all three models | The metrics rank controllers sensibly |
| `Session.run()` equals `simulate()` | Session adds nothing of its own |
| 100 quick edits during a run: the last result matches the last edit | No outdated result can win |
| Cancel, a crashing controller, and undo during a run | Session survives the awkward cases |
| `day_night` room against a much finer step | One-minute steps are fine enough |

**[S3-D10]** One pull request per milestone, as before:

| # | Contents | What you can try afterwards |
|---|---|---|
| M1 | Recipe segments, `points`, `[room]`, optional `t_end_s`, `ctx.setpoint_rate`, paths into lists | Run a multi-day recipe |
| M2 | Metrics, `compare()`, table in `bathsim run` | Score your own controller |
| M3 | `describe()` for scenarios, `progress` and `cancel` | List every adjustable value with its range |
| M4 | `Session` | Drive it from a Python prompt |
| M5 | 3-day example recipe with metrics, reference scenarios, docs | Read `docs/metrics.md` and `docs/session.md` |

**Not in Stage 3:** any window (3c and 7), fitting and log replay (4), sweeps, model families and thinning long results for plotting (5), better controllers (6). A 3-day run still takes roughly 15 to 40 s until Stage 3b.

---

## 8. Decisions

All approved by Tommy on 25 Dec 2026.

| # | Question | Recommendation |
|---|---|---|
| S3-D1 | Do recipes follow the clock, or wait for the bath to reach temperature? | The clock. Metrics flag a hold that was too short |
| S3-D2 | Allow any Python function as a target? | No. Use a `points` list, which can be saved and works in C++. This changes the roadmap |
| S3-D3 | Give controllers the target's slope? | Yes, as `ctx.setpoint_rate` |
| S3-D4 | Where does a changing room temperature go? | A new `[room]` section. Without it, nothing changes |
| S3-D5 | Window for the cooling-rate error? (was D-3.2) | 10 min as the main score, 60 min beside it |
| S3-D6 | What counts as a reversal? (was D-3.1) | A climb of more than 0.05 °C. Readings are averaged over 1 min first |
| S3-D7 | Score which temperature? | The exact probe temperature and the measured one. This changes the roadmap, which says water |
| S3-D8 | What does Session do with a bad value? | Keep it, list the problem, and refuse to run |
| S3-D9 | What if a value changes during a run? | The newest wins. A run older than 0.25 s is cancelled |
| S3-D10 | One pull request per milestone? | Yes |
