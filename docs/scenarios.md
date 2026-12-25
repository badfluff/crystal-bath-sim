# Running scenarios and writing your own controller

A **scenario** is a TOML file that describes one run completely: the model, controller, target, heater, starting point and length. The same file always gives the same numbers.

## Run one

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml
```

This prints a summary and a [table of scores](metrics.md), and saves a plot, the data and the scores in `out/`. To compare up to three runs on one plot and in one table, list them:

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml configs/scenarios/my_pi.toml
```

To try a different value without editing the file, use `--set`:

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml --set controller.params.Ki=0.00005
```

To see every value you can set this way, with its range and meaning:

```bash
uv run bathsim settings configs/scenarios/heat_to_50.toml
```

## Write your own controller

1. Copy `controllers/my_pi.py` and give the class and its registered name a new name.
2. Copy `configs/scenarios/my_pi.toml` and point `name` and `file` at your controller.
3. Run it.

`update(ctx)` is called once at the start of each PWM period and returns a duty from 0 to 1. What `ctx` holds:

| Field | Meaning |
|---|---|
| `t`, `dt` | Time now, and seconds since the last decision |
| `setpoint` | Target now |
| `setpoint_rate` | Slope of the target now, in °C per hour (negative while cooling) |
| `measured` | Newest sensor reading |
| `readings` | Every reading since the last decision, each with `t_sample`, `t_ready` and `T_C` |
| `setpoint_at(t)` | Target at any other time, to look ahead along a ramp |
| `signals` | Other measured values, when there are any |

Parameters you declare with `param(...)` can be set under `[controller.params]`. Anything you return from `telemetry()` is saved in the CSV.

Controllers can also be [written in C++](cpp-controllers.md), which makes long runs five to ten times faster.

Loading a scenario with a `file` runs that file, so only run scenarios you trust.

## Recipes

A recipe is a list of segments, one after another. [`recipe.toml`](../configs/scenarios/recipe.toml) is a short example, and [`grow_3day.toml`](../configs/scenarios/grow_3day.toml) is a full 3-day run.

```toml
[setpoint]
kind = "recipe"

[[setpoint.segments]]
kind = "step"
to_C = 55
duration_h = 4

[[setpoint.segments]]
kind = "ramp"
to_C = 50
rate_C_per_h = 0.5
```

| Segment | Settings | What the target does |
|---|---|---|
| `step` | `to_C`, `duration_h` | Jumps to a temperature and stays there |
| `ramp` | `to_C`, `rate_C_per_h` | Moves at a steady rate, up or down |
| `hold` | `duration_h` | Stays where it is |

- The first segment must be a `step`, which gives the starting temperature.
- Segments follow the clock. A ramp starts on time even if the bath hasn't settled, so give a `step` enough time to heat up and settle.
- To change one segment, use its position, counting from 0: `--set "setpoint.segments[1].rate_C_per_h=1"`.
- `sim.t_end_s` can be left out for `recipe`, `ramp` and `points`: the run then stops when the target ends.

## Curves from points

For any other shape, list times and temperatures. They are joined by straight lines, and two points at the same time make a jump:

```toml
[setpoint]
kind = "points"
t_h = [0, 24, 48, 72]
T_C = [55, 54.3, 49.1, 35]
```

Or read them from a CSV file, relative to the scenario file:

```toml
[setpoint]
kind = "points"
file = "my_curve.csv"
column = "T_C"          # the default
```

The file needs a time column: `t_h` (hours), `t_s` or `t` (seconds), or `timestamp` in our own logs. In a log, the target is in the column `target`.

## Room temperature

Set `initial.T_room` for a room that stays the same. For one that changes, leave that out and add a `[room]` section:

```toml
[room]
kind = "day_night"
mean_C = 20.6
swing_C = 2             # warmest minus coldest
warmest_at_h = 16       # hours after the run starts
```

`kind = "points"` works here too, for example with the `T_room` column of a log.

## The sections

| Section | Settings | If left out |
|---|---|---|
| `[model]` | `name`, `param_set`, and changes under `[model.params]` | `empirical_sopdt` with its session 5 fit |
| `[controller]` | `name`, `param_set`, `file`, and changes under `[controller.params]` | required |
| `[setpoint]` | `kind` (`constant`, `step`, `ramp`, `recipe` or `points`) and its settings | required |
| `[room]` | `kind` (`constant`, `day_night` or `points`) and its settings | constant, at `initial.T_room` |
| `[sensor]` | `name` (`ds18b20` or `ideal`) and its numbers | `ds18b20` |
| `[actuator]` | `name` (`averaged` or `slow_pwm`), `period_s`, `P_rated_W` | `averaged`, 2 s, 180 W |
| `[solver]` | `name` and its options | `rk4` |
| `[initial]` | `mode` (`rest`, `steady` or `explicit`), `T_room`, `T_probe`, ... | at rest in a 20 °C room |
| `[sim]` | `t_end_s`, `record_dt_s`, `decide_on`, `seed`, `engine` | `t_end_s`: when the target ends |

`sim.engine` says what does the calculation. `"auto"`, the default, uses the [C++ engine](../cpp/README.md) if it's installed and has every block of the scenario, and Python otherwise. `"cpp"` and `"python"` insist on one of them. The results are the same, and `bathsim run` prints which one ran.

Mistakes are all reported together, with the path of each bad value.

## From Python

```python
from bathsim import api

scn = api.load_scenario("configs/scenarios/heat_to_50.toml")
for Ki in (0.0003, 0.0001, 0.00003):
    r = api.simulate(scn.with_value("controller.params.Ki", Ki))
    print(Ki, r["T_probe"].max())
```

Long runs can report progress and be stopped:

```python
import threading

stop = threading.Event()          # call stop.set() from anywhere to cancel
try:
    r = api.simulate(scn, progress=lambda f: print(f"{100 * f:.0f} %"), cancel=stop.is_set)
except api.SimulationCancelled:
    print("stopped")
```

`api.describe(scn)` lists every adjustable value as a `Setting`: its path for `with_value`, the value in effect, unit, range, choices and a one-line description. A front end can build its sliders and menus from that list.
