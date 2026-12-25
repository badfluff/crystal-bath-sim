# The engine

The engine is the C++ part of the simulator. It computes everything that happens over time. Python sets up runs, scores them and shows them. This page explains how the two work together and why the results can be trusted. For writing controllers, see [Writing a controller](controllers.md). To install it, see [`engine/README.md`](../engine/README.md).

## Who does what

| Part | Language | Holds |
|---|---|---|
| Engine, `engine/` | C++ | Models, solvers, sensors, heater, dead time, the run loop, steady states, controllers |
| Interface, `src/bathsim/` | Python | Scenario files, recipes, parameter sets, logs, metrics, `Session`, plots |

Recipes are in Python because they only turn into a list of straight pieces, which the engine then follows.

```
 scenario.toml ─► Python: checks, starting state, target pieces, room steps, sensor noise
                     │
                     ▼
                  C++: the event loop, with model, solver, sensor, heater, delay, controller
                     │
                     ▼
                  Python: SimResult ─► scores, plots, Session
```

`src/bathsim/engine.py` is the only Python file that talks to the engine, and `engine/src/bindings.cpp` the only C++ file that knows about Python. The order of events in a run is explained at the top of `engine/src/loop.hpp`.

## How Python knows what the engine can do

The engine describes itself. Each model, solver, sensor and heater lists its parameters in C++, with default, range, unit and description. When Python starts, it reads that list and makes its settings, checks and choices from it. So the interface can't offer a block the engine doesn't have, and a scenario that asks for one gets a clear error before the run starts.

```python
from bathsim import api

[m.name for m in api.list_models()]
m = api.make_model("theoretical_4node", R_tote_room_K_per_W=0.5)
m.hold_power(50, 20)            # watts that hold 50 °C in a 20 °C room
x, u = m.steady_state(50, 20)
A, B, C, D = m.linearize(x, 20)
```

## Changing it

| What you change | What to do |
|---|---|
| A controller file, or anything in a scenario | Nothing |
| Anything in `engine/` | `uv sync` (about 5 to 10 s) |

**To add a model:**

1. Copy the file in `engine/src/models/` that is closest to it. Change the equations, the parameters and the description. Leave out `default_param_set` until there is a fitted set; the defaults in the file are used then.
2. Add it to the list in `engine/src/models.cpp`.
3. Run `uv sync`. It is now in `api.list_models()`, in scenarios and in `bathsim settings`.
4. Add it to a [reference scenario](../configs/reference/README.md), which `tests/test_reference.py` insists on, and make its saved results.

Solvers, sensors and heaters work the same way, each in its own file in `engine/src/`.

**A new kind of feature,** such as a second heater, also needs a change in `engine.py`, which has to pass it along. Then raise `VERSION` in both `src/bathsim/engine.py` and `engine/python/bathsim_engine/__init__.py`. An engine that wasn't rebuilt is then reported.

## Why the results can be trusted

| Test | What it checks |
|---|---|
| `test_reference_results.py` | The results are still those of the original Python engine: five hand-made scenarios, 20 random ones and an open-loop run of each model |
| `test_model_*.py` | The physics: exact solutions, energy balance, steady states, and replays of real logs |
| `test_crosscheck.py` | SciPy solves the same equations independently, for every model |
| `test_closedloop.py`, `test_sensors_and_heaters.py` | Timing: when the sensor reads, the controller decides and the relay switches |
| `test_controllers.py` | The firmware PID gives the duties the real board logged |

The simulator was first written in Python. The C++ engine gave exactly the same results, and then replaced it. The saved results are from that Python version, so they also check the C++ code independently.

**If you change the physics on purpose,** the saved results no longer fit. Make them again with `uv run python tests/reference_runs.py`. From then on they only guard against accidental changes, and the physics tests and SciPy show whether the change is right.

The compiler may not merge a multiplication and an addition into one step (`-ffp-contract=off`, and `/fp:precise` on Windows), so that results depend less on the computer. Another processor can still differ in the last digit. Such a difference stays tiny, unless it moves a temperature across a rounding edge of the sensor.

## How fast it is

The 3-day recipe in `grow_3day.toml` takes 0.1 to 0.2 s to simulate, depending on the model, and about 0.1 s to score (cloud Linux machine). Measure your own computer with:

```bash
uv run python scripts/benchmark.py
```

The Python version took 14 s. A 3-day run has about a million events, and between events the solver evaluates the model four times per step. Python looks up names and creates objects for each of these. C++ knows all the types beforehand, so a model evaluation is a handful of machine instructions.
