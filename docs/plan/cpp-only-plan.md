# One engine: moving to C++ only

*Approved by Tommy on 25 Dec 2026 (PR 26), and built in PRs 27 to 30. Fits between Stage 3b and the tuning window (3c).*

*The last commit with the Python engine is `f4fc573`. To look at it: `git checkout f4fc573`.*

## Goal

One engine, written in C++, with C++ controllers. Python sets up runs, scores them and shows them. The interface can't offer something the engine is unable to do.

This replaces the roadmap's rule that the Python engine stays as the reference. Its job was to check the C++ engine, and that is done: the two gave identical results on 5 reference scenarios and 100 random ones.

## The rule for what goes where

- **Engine (C++):** anything that computes what happens over time: models, solvers, sensors, heater, delays, the run loop, steady states, controllers.
- **Interface (Python):** anything that happens before or after a run: scenario files, recipes, parameter sets, logs, metrics, `Session`, plots, later the window.

Recipes stay in Python because they only turn into a list of straight pieces, which the engine then follows.

## Project structure

```
engine/                      the engine, all C++ (today: cpp/)
  include/bathsim/           controller.hpp, shared with controllers and the ESP32
  src/                       models, solvers, sensor, heater, loop
  src/bindings.cpp           the only C++ file that knows about Python
  controllers/               built-in controllers
src/bathsim/                 the interface, all Python
  api.py                     what front ends use
  engine.py                  the only Python file that talks to the engine
  scenario, recipes, metrics, session, logs, plots
controllers/                 your controllers (.cpp)
tests/
```

The folders `src/bathsim/solvers/`, `models/`, `sensors/` and `actuators/` go away, along with the Python controllers and the Python run loop.

The engine stays a separate package, so editing Python never triggers a C++ build. It becomes a normal dependency: a plain `uv sync` builds it, and `--extra cpp` and the `sim.engine` setting disappear.

## How the interface knows what the engine can do

The engine describes itself. Today each model's parameters are listed twice, once in Python (with limits, units and descriptions) and once in C++. After this, they are listed only in C++, next to the equations. This is how C++ controllers already work.

When Python starts, it asks the engine for its models, solvers, sensors and heater types, with their parameters. Settings, validation and later the sliders all come from that answer. So:

- Adding a model or a parameter means editing C++ only, and it then shows up in the interface.
- A scenario that asks for something the engine doesn't have gets a clear error before the run starts.
- If the installed engine doesn't match the Python code, there is one error that says to run `uv sync`. This check exists today.

A new kind of feature, such as a second heater, still needs a change on both sides, because Python has to pass it along.

## What the C++ engine still lacks

| Only in Python today | Used for | Plan |
|---|---|---|
| Open-loop runs (known heater power, no controller) | Comparing models with logs, and fitting in Stage 4 | Add to C++. Fitting gets much faster too. |
| Steady states and `hold_power` | Starting a run at a steady temperature | Move to C++ |
| `linearize` | Control design in Stage 6 | Move to C++ |
| SciPy solver | An independent check of the solvers | Keep in the tests only. The engine offers its derivatives to Python for this. |
| Extra measured signals for the controller, such as tote air | Nothing yet | Drop. Add to C++ when the tote sensor exists. |

## How we still know the results are right

1. Before deleting the Python engine, save its results for the reference scenarios and some random ones as files. The tests compare the C++ engine with them, within a small tolerance.
2. The physics tests stay and run on the C++ engine: exact solutions, energy balance, steady states, and the comparison with logged data.
3. SciPy integrates the same equations independently, as now.
4. The Python engine stays in Git history. The top of this page names the last commit that has it.

When the physics is changed on purpose, the saved results have to be made again with the C++ engine. From then on they guard against accidental changes. The physics tests and SciPy are what show that a change is correct.

## Decisions

- **S3e-D1: Delete the Python engine completely.** Keeping it frozen as a second choice brings back the problem of an interface asking for what it can't do.
- **S3e-D2: Drop Python controllers too.** `my_pi.py` goes, `my_pi.cpp` stays. Every controller you tune can then go to the ESP32.
- **S3e-D3: The engine describes its own parameters.** The alternative is keeping the two lists and testing that they match, which is less work now and more work for every new model.
- **S3e-D4: Nothing runs on native Windows until Stage 3d.** Today the Python engine does. Until 3d, everything runs in WSL, including the tuning window. A Qt window from WSL needs WSLg, which comes with current WSL on Windows 10 and 11. If the window works badly there, 3d moves ahead.

## Steps, one PR each

1. **Save the Python results,** and add open-loop runs, steady states and `linearize` to C++, compared with the Python versions while both still exist.
2. **Let the engine describe itself,** and build settings and validation from that.
3. **Delete the Python engine and Python controllers,** move the tests to the C++ engine, and make the engine a normal dependency.
4. **Rename `cpp/` to `engine/`,** tidy the Python folders, and update the docs and roadmap.

**Done when:** no simulation code is left in Python, a new model can be added by editing only C++, all tests pass, and a 3-day run is as fast as now.
