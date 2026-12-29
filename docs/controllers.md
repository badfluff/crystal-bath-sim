# Writing a controller

Controllers are written in C++, in one `.cpp` file each. The same file is written so that the ESP32 firmware can use it.

The firmware (Rotary-Crystalizer repository) gets the built-in controllers in `engine/controllers/` from here, at a fixed commit. PlatformIO finds them through `library.json`.

## Try the example

```bash
uv run --extra plot bathsim run configs/scenarios/my_pi.toml
```

In the window (`bathsim gui`), *Make a copy to edit…* does the first two steps, and every save runs it again. To make your own by hand:

1. Copy [`controllers/my_pi.cpp`](../controllers/my_pi.cpp). Change the class, and the name in the last line.
2. Copy `configs/scenarios/my_pi.toml` and point it at your controller:

   ```toml
   [controller]
   name = "my_pi"
   file = "../../controllers/my_pi.cpp"   # relative to the scenario
   ```
3. Run it.

There is no build step. The file is compiled when a scenario first uses it and after every edit. Mistakes are reported with their line number.

Loading a scenario with a `file` runs that file, so only run scenarios you trust.

## The parts

| Part | Required | What it does |
|---|---|---|
| `params[]` | if there are any | Name, default, lowest and highest value, unit and description of each parameter. Add `Scale::log` at the end for a logarithmic slider |
| Constructor | yes | Gets the values as `const double* p`, in the order of `params[]` |
| `reset(initial_duty)` | yes | Starts a new run. `initial_duty` was already holding the bath steady, or is 0 |
| `update(ctx)` | yes | Returns a duty from 0 to 1, once at the start of each PWM period |
| `telemetry_names[]`, `telemetry(out)` | no | Internal values to save in the results |
| `BATHSIM_CONTROLLER(...)` | yes | Class, name for scenarios, description |

Parameters can be set under `[controller.params]` in a scenario.

What `ctx` holds:

| Field | Meaning |
|---|---|
| `t`, `dt` | Time now, and seconds since the last decision |
| `setpoint` | Target now |
| `setpoint_rate` | Slope of the target now, in °C per hour (negative while cooling) |
| `measured` | Newest sensor reading |
| `readings` | Every reading since the last decision, each with `t_sample`, `t_ready` and `T_C`. Loop over them with `for (const Reading& r : ctx.readings)` |
| `setpoint_at(t)` | Target at any other time, to look ahead along a ramp |

Everything in it is also available on the ESP32, so true water and plate temperatures are never included.

## What to watch out for

- **A bug can crash the whole program.** C++ doesn't check list indexes. Writing past the end of an array may stop the simulator without a message, or quietly give wrong numbers.
- **An endless loop can't be cancelled.**
- **Give every member a starting value,** either where it is declared or in `reset`. Otherwise it holds whatever was in memory.
- **Keep it suitable for the board:** no files, no threads, no exceptions, and fixed-size arrays in place of `std::vector`. See `engine/controllers/firmware_pid.cpp` for a ring buffer.
- **`ctx` and `ctx.readings` are only valid during `update()`.** Copy the values you want to keep, never a pointer to them.
- `1 / 2` is 0 in C++, because both are whole numbers. Write `1.0 / 2`.

## When something is wrong

Run with checks turned on. The program then stops at the first bad array index and prints the file and line:

```bash
BATHSIM_CHECKED=1 uv run bathsim run configs/scenarios/my_pi.toml
```

This works on Linux and WSL only, because Microsoft's compiler has no such checks.

```
bad.cpp:7:62: runtime error: index 3 out of bounds for type 'double [3]'
```

It finds bad indexes into fixed-size arrays and `std::vector`, whole numbers divided by zero, and similar mistakes. It doesn't find members without a starting value.

## Checking one against a real log

`replay_controller` feeds a controller the temperatures of a log, and returns what it would have done:

```python
from bathsim import api

run = api.load_log("data/logs/session_2.csv")
gains = api.find_param_set("firmware_pid", "session2_2026-07-15").params
pid = api.CONTROLLERS.get("firmware_pid")(gains)
out = api.replay_controller(pid, run)      # compare out.duty with run.duty
```

## How it works

The compiler turns the file into a small library, which is loaded while the simulator runs. The library describes its own parameters, so ranges, `bathsim settings` and sliders work without any Python code.

Compiled libraries are kept in `~/.cache/bathsim/controllers/` (on Windows `%LOCALAPPDATA%\bathsim\controllers`), one for each version of each file. You can delete that folder at any time.
