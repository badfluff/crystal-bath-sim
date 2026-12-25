# Running scenarios and writing your own controller

A **scenario** is a TOML file that describes one run completely: the model, controller, target, heater, starting point and length. The same file always gives the same numbers.

## Run one

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml
```

This prints a one-line summary and saves a plot and a CSV in `out/`. To compare up to three runs on one plot, list them:

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml configs/scenarios/my_pi.toml
```

To try a different value without editing the file, use `--set`:

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml --set controller.params.Ki=0.00005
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
| `measured` | Newest sensor reading |
| `readings` | Every reading since the last decision, each with `t_sample`, `t_ready` and `T_C` |
| `setpoint_at(t)` | Target at any other time, to look ahead along a ramp |
| `signals` | Other measured values, when there are any |

Parameters you declare with `param(...)` can be set under `[controller.params]`. Anything you return from `telemetry()` is saved in the CSV.

Loading a scenario with a `file` runs that Python file, so only run scenarios you trust.

## The sections

| Section | Settings | If left out |
|---|---|---|
| `[model]` | `name`, `param_set`, and changes under `[model.params]` | `empirical_sopdt` with its session 5 fit |
| `[controller]` | `name`, `param_set`, `file`, and changes under `[controller.params]` | required |
| `[setpoint]` | `kind` (`constant`, `step` or `ramp`) and its numbers | required |
| `[sensor]` | `name` (`ds18b20` or `ideal`) and its numbers | `ds18b20` |
| `[actuator]` | `name` (`averaged` or `slow_pwm`), `period_s`, `P_rated_W` | `averaged`, 2 s, 180 W |
| `[solver]` | `name` and its options | `rk4` |
| `[initial]` | `mode` (`rest`, `steady` or `explicit`), `T_room`, `T_probe`, ... | at rest in a 20 °C room |
| `[sim]` | `t_end_s`, `record_dt_s`, `decide_on`, `seed` | `t_end_s` is required |

Mistakes are all reported together, with the path of each bad value.

## From Python

```python
from bathsim import api

scn = api.load_scenario("configs/scenarios/heat_to_50.toml")
for Ki in (0.0003, 0.0001, 0.00003):
    r = api.simulate(scn.with_value("controller.params.Ki", Ki))
    print(Ki, r["T_probe"].max())
```
