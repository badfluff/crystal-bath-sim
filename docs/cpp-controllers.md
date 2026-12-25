# Writing a controller in C++

A C++ controller runs five to ten times faster than a Python one on the C++ engine: about 0.1 s for a 3-day run, against 0.6 to 1.3 s. The same file is written so that the ESP32 firmware can use it. You need Linux or WSL with `g++`, and the engine: `uv sync --extra cpp`.

Sketch new ideas [in Python](scenarios.md) first. Move one to C++ when you want to tune it or put it on the board.

## Try the example

```bash
uv run --extra plot bathsim run configs/scenarios/my_pi_cpp.toml
```

[`controllers/my_pi.cpp`](../controllers/my_pi.cpp) is the same controller as `my_pi.py`. To make your own, copy it, change the class and the name in the last line, and point a scenario at it:

```toml
[controller]
name = "my_pi"
file = "../../controllers/my_pi.cpp"
```

There is no build step. The file is compiled when a scenario first uses it and after every edit. Mistakes are reported with their line number.

## The parts

| Part | Required | What it does |
|---|---|---|
| `params[]` | if there are any | Name, default, lowest and highest value, unit and description of each parameter. Add `Scale::log` at the end for a logarithmic slider |
| Constructor | yes | Gets the values as `const double* p`, in the order of `params[]` |
| `reset(initial_duty)` | yes | Starts a new run. `initial_duty` was already holding the bath steady, or is 0 |
| `update(ctx)` | yes | Returns a duty from 0 to 1, once per PWM period |
| `telemetry_names[]`, `telemetry(out)` | no | Internal values to save in the results |
| `BATHSIM_CONTROLLER(...)` | yes | Class, name for scenarios, description |

`ctx` has the same fields as [in Python](scenarios.md#write-your-own-controller), except `signals`. Loop over new readings with `for (const Reading& r : ctx.readings)`.

## What to watch out for

- **A bug can crash the whole program.** Python checks every list index, and C++ doesn't. Writing past the end of an array may stop the simulator without a message, or quietly give wrong numbers.
- **An endless loop can't be cancelled.**
- **Give every member a starting value,** either where it is declared or in `reset`. Python complains about a missing one, and C++ uses whatever was in memory.
- **Keep it suitable for the board:** no files, no threads, no exceptions, and fixed-size arrays in place of `std::vector`. See `cpp/controllers/firmware_pid.cpp` for a ring buffer.
- **`ctx` and `ctx.readings` are only valid during `update()`.** Copy the values you want to keep, never a pointer to them.
- `1 / 2` is 0 in C++, because both are whole numbers. Write `1.0 / 2`.

## When something is wrong

Run with checks turned on. The program then stops at the first bad array index and prints the file and line:

```bash
BATHSIM_CHECKED=1 uv run bathsim run configs/scenarios/my_pi_cpp.toml
```

```
bad.cpp:7:62: runtime error: index 3 out of bounds for type 'double [3]'
```

It finds bad indexes into fixed-size arrays and `std::vector`, whole numbers divided by zero, and similar mistakes. It doesn't find members without a starting value.

## How it works

The compiler turns the file into a small library, which is loaded while the simulator runs. The library describes its own parameters, so ranges, `bathsim settings` and sliders work without any Python code.

Compiled libraries are kept in `~/.cache/bathsim/controllers/`, one for each version of each file. You can delete that folder at any time.

A C++ controller also works on the Python engine, and with `replay_controller`, which compares it with a real log.
