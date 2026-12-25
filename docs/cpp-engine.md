# The C++ engine

The simulator has two engines. The Python one is the reference: easy to read and change. The C++ one does the same calculations more than 100 times faster. This page explains how it works and why it can be trusted. For writing controllers, see [Writing a controller in C++](cpp-controllers.md). To install it, see [`cpp/README.md`](../cpp/README.md).

## How fast it is

The 3-day recipe in `grow_3day.toml` with the example PI controller, on a cloud Linux machine:

| Engine | Controller | Simulation |
|---|---|---|
| Python | Python | 13.9 s |
| C++ | Python | 0.57 s |
| C++ | C++ | 0.09 s |

Calculating the scores takes another 0.1 s or so with either engine. Measure your own computer with:

```bash
uv run --extra cpp python scripts/engine_benchmark.py
```

**Why the difference is so large:** a 3-day run has about a million events (samples, finished readings, decisions, records), and between events the solver evaluates the model four times per step. Python looks up names and creates objects for each of these. C++ knows all the types beforehand, so a model evaluation is a handful of machine instructions. A controller in Python keeps the C++ engine waiting at each of its 130,000 decisions, which is where most of the 0.57 s goes.

## Who does what

```
 scenario.toml ─► Python: checks, starting state, target pieces, room steps, sensor noise
                     │  RunSetup
                     ▼
                  C++: the event loop, with model, solver, sensor, heater, delay, controller
                     │  LoopOutput
                     ▼
                  Python: SimResult ─► scores, plots, Session
```

The split is in `core/closedloop.py`. `run_closed_loop` builds a `RunSetup`, gives it to one of two loops (`_python_loop` in the same file, or `loop` in `cpp_engine.py`), and turns the `LoopOutput` into a `SimResult`. Everything outside the loop is shared, so the engines can only disagree inside it.

`cpp/src/loop.cpp` follows `_python_loop` step by step. Read them side by side.

**Choosing:** `sim.engine = "auto"` uses C++ when it is installed and has every block of the run. `result.meta["engine"]` says which one ran, and `result.meta["why_python"]` why it wasn't C++.

## Why the results can be trusted

| Test | Compares |
|---|---|
| `tests/test_cpp_engine.py` | The five [reference scenarios](../configs/reference/README.md), sensor noise, explicit radiation, a changing room |
| `tests/test_cpp_random.py` | 100 short scenarios with random blocks and numbers |
| `tests/test_cpp_controllers.py` | Each built-in controller in both languages, and the C++ PID with what the real board did in session 2 |

They allow 1e-9 °C. On the machine these were written on, the difference is exactly zero, for three reasons:

- The C++ code does its arithmetic in the same order as the Python code. Computers round after every operation, so `(a + b) + c` and `a + (b + c)` can differ in the last digit.
- The compiler may not merge a multiplication and an addition into one step (`-ffp-contract=off`), since that rounds once where Python rounds twice.
- Python draws the sensor's random noise for both engines.

Another compiler or processor can still differ in the last digit, mostly in `exp()`. Such a difference stays tiny, unless it moves a temperature across a rounding edge of the sensor. That didn't happen in any run so far.

## Changing it

| What you change | What to do |
|---|---|
| A controller file, or anything in a scenario | Nothing |
| Anything in `cpp/` | `uv sync --extra cpp` (about 5 to 10 s) |

**To add a model:** write it in Python first, with its parameters. Until it also exists in C++, runs with it use the Python engine. Then add a class and one line in `cpp/src/models.cpp`, and one line in `MODELS` in `cpp_engine.py`. A missing or misspelled parameter name is an error at the start of a run. The random tests pick up the new model by themselves. Add it to a reference scenario too, which `tests/test_reference.py` insists on.

**If the engines ever disagree,** run the scenario with all four combinations of engine and controller language. That shows whether the loop or the controller is responsible.

If you change what Python and C++ pass to each other, raise `VERSION` in both `cpp_engine.py` and `cpp/python/bathsim_engine/__init__.py`. An engine that wasn't rebuilt is then reported and not used.
