# Stage 3b implementation plan: the C++ engine

*25 Dec 2026. **Status: approved by Tommy 25 Dec 2026,** with one change: Linux and WSL come first, and native Windows moves to a new Stage 3d (§6).*
*All four milestones are done (PRs 21 to 24). The engines give identical results on every test scenario, and the 3-day recipe takes about 0.1 s on the cloud machine. The speed on your PC still has to be measured. How it works: [The C++ engine](../cpp-engine.md).*

*Read with the [roadmap](crystal-bath-simulator-roadmap.md) (Stage 3b in §8), the [Stage 3 plan](stage-3-plan.md) (§6, what crosses into C++) and [architecture](../architecture.md).*

Items tagged **[S3b-Dn]** are decisions for Tommy, each with a recommendation. They are collected in §9. Where this plan differs from the roadmap, this plan wins, and the roadmap gets an addendum in the first pull request.

---

## 1. Goal

Rewrite the calculation core in C++ so that a 3-day run takes well under a second, and check it against the Python engine.

**When Stage 3b is done you can:**

- run any existing scenario file unchanged, about 100 times faster;
- write a controller in one `.cpp` file, point a scenario at it, and run it without a separate build step;
- use that same file in the ESP32 firmware;
- do all of this on Linux and WSL. Windows follows in Stage 3d.

There is still no window. That is Stage 3c, and it needs this speed.

---

## 2. What I checked before writing this

These were throwaway tests on a Linux cloud machine.

**Both engines can agree almost exactly.** C++ and Python will differ in the last digits. The worry was that rounding in the sensor could turn such a tiny difference into a different reading, and then a different run. I shifted the starting temperatures of all five reference scenarios and compared:

| Shift at the start | Largest temperature difference in any of the five | DS18B20 readings that changed |
|---|---|---|
| 0.000000000001 °C (1e-12) | 5e-11 °C | 0 |
| 1e-10 °C | 5e-9 °C | 0 |
| 1e-8 °C | 5e-7 °C | 0 |

The 3-day recipe behaved the same way: 1e-12 °C of shift stayed at 1e-12 °C, with none of its 316,097 readings changed.

**`float` and `double` give slightly different controllers.** I ran the firmware PID in `float`, as the ESP32 does today, against the same PID in `double`:

| Run | Largest temperature difference | Rate error on the 0.25 °C/h ramp (10 min, RMS) |
|---|---|---|
| Reference 2 (short recipe) | 0.005 °C | – |
| 3-day recipe | 0.03 °C | 0.051 against 0.053 °C/h |

So `float` is good enough for control, but it could never pass a strict comparison.

**nanobind compiles much faster than pybind11.** The same small binding file took 0.8 to 1.3 s with nanobind and 6.5 to 6.7 s with pybind11.

**Loading a separately compiled controller works, and costs almost nothing.** One call into it took 11 nanoseconds, and a 3-day run makes about 130,000 of them. Compiling one took 0.1 s with g++.

**The engine can be an optional install.** With it as a separate package, `uv sync` works without a compiler, and `uv sync --extra cpp` builds it (4 s for the prototype, and nothing to do when no file changed).

**Scoring will soon take as long as simulating.** The 3-day recipe takes 16 s in Python today. The earlier C++ prototype needed 0.17 s for a similar run, and scoring takes 0.15 to 0.3 s on top. That is fine for this stage. In 3c, the window can draw the plot first and fill in the scores a moment later.

---

## 3. What goes where

```
 scenario.toml
      │
      ▼
 PYTHON  checks the scenario, loads parameters, works out the starting state,
         turns the target into pieces and the room into steps
      │  plain numbers and lists
      ▼
 C++     event loop, model, solver, sensor, heater, delay  ◄──►  controller (own small library)
      │  arrays
      ▼
 PYTHON  SimResult ──► metrics, plots, Session
```

Python prepares everything and C++ only runs the loop. This keeps the C++ small:

| Stays in Python | Why |
|---|---|
| Finding the steady state for `mode = "steady"` | It runs once per simulation, and C++ would need its own root finder |
| Parameter names, units, ranges, checks | There should be one copy |
| Building `SimResult` from the arrays | Both engines share this code, so they can't disagree about it |
| `linearize`, the `scipy` solver, open-loop runs | Used for analysis and tests, where speed doesn't matter |

`run_closed_loop` is therefore split into three steps: prepare, loop, assemble. Python and C++ each have their own middle step. The split comes first, and the existing tests must pass unchanged.

**Models and solvers** are ordinary C++ classes with virtual functions, matching the Python ones by name. There are five models and two solvers (`euler`, `rk4`).

**Same noise on both engines [S3b-D1].** The reference README says C++ can't reproduce NumPy's random numbers. It doesn't have to: Python can draw all the noise before the run and pass it in as a list. I checked that this gives exactly the same numbers as drawing them one at a time. Noisy runs can then be compared exactly too, and the same seed means the same run on either engine.

### Files

```
cpp/
  pyproject.toml, CMakeLists.txt      its own package, bathsim-engine
  include/bathsim/controller.hpp      the only file a controller includes
  src/                                loop, models, solvers, sensor, heater, bindings
  controllers/                        firmware_pid.cpp, bang_bang.cpp, constant_duty.cpp
controllers/my_pi.cpp                 example, next to my_pi.py
```

---

## 4. Choosing the engine

One new setting **[S3b-D2]**:

```toml
[sim]
engine = "auto"      # or "cpp" or "python"
```

- **`auto`** (the default) uses C++ if it is installed and has every block the scenario needs. Otherwise it uses Python.
- **`cpp`** refuses to run if something is missing, and `validate()` says what: *"model 'my_model' exists only in Python. Use engine = "python" or "auto"."*
- **`python`** always uses the reference engine.

`bathsim run` prints which engine ran and why, and the result's `meta` records it, so a slow run is never a mystery. `Session`, the metrics and any front end work the same with both.

**The engine is a separate, optional package [S3b-D3].** Without it, everything still works in Python, and no compiler is needed. Building it into `bathsim` would mean that a missing or broken compiler stops the whole project from installing.

---

## 5. Controllers in C++

### 5.1 One file

```cpp
#include <bathsim/controller.hpp>

using namespace bathsim;

class MyPI {
public:
    static constexpr ParamInfo params[] = {
        // name, default, min, max, unit, description
        {"Kp", 0.05,    0, 1,    "1/°C",     "Duty per degree of error"},
        {"Ki", 0.00002, 0, 0.01, "1/(°C·s)", "Integral gain"},
    };

    explicit MyPI(const double* p) : Kp(p[0]), Ki(p[1]) {}

    void reset(double initial_duty) { integral = initial_duty; }

    double update(const Context& ctx) {
        double error = ctx.setpoint - ctx.measured;
        integral += Ki * error * ctx.dt;
        return Kp * error + integral;
    }

private:
    double Kp, Ki, integral = 0;
};

BATHSIM_CONTROLLER(MyPI, "my_pi", "Plain PI, as simple as possible")
```

`Context` has the same fields as in Python: `t`, `dt`, `setpoint`, `measured`, `readings`, `setpoint_at(t)` and `setpoint_rate`. Two parts are not shown: an optional list of telemetry values, and a "log scale" flag for parameters. `ctx.signals` is left out until a scenario can fill it (Stage 4, tote air).

**The file describes its own parameters [S3b-D4].** Python reads them from the compiled library, so range checks, `bathsim settings` and the Stage 3c sliders work for a C++ controller with no Python file beside it.

### 5.2 Running it

```toml
[controller]
name = "my_pi"
file = "../../controllers/my_pi.cpp"     # .cpp instead of .py
```

**Python compiles the file when needed [S3b-D5]:** on the first run, and after an edit. Compiled copies go into a cache folder outside the project. Compiler errors arrive like any other problem with a controller file, with the file and line number.

Each version gets its own file name, because Linux would otherwise keep using the version it loaded first.

### 5.3 Every combination works

| | Python controller | C++ controller |
|---|---|---|
| **Python engine** | as today | yes, through a small wrapper |
| **C++ engine** | yes, about 1.5 s for 3 days | yes, about 0.2 s for 3 days |

The wrapper is worth having. If the engines ever disagree, swapping one part at a time shows which one is responsible. It also lets `replay_controller` check a C++ controller against a real log, as we did with session 2.

**The three built-in controllers exist in both languages [S3b-D6],** and tests keep them equal. The C++ engine uses the C++ version. New controllers need only one language, whichever you prefer.

### 5.4 On the ESP32

- **`double` in the simulator and on the board [S3b-D7].** The simulator then runs exactly the arithmetic the board runs. The ESP32 has no hardware for `double`, so it is slower there. The PID does a few hundred operations every 2 s, which I estimate at well under a millisecond. I'd measure that before relying on it.
- **C++17 on the board too.** PlatformIO's ESP32 setup defaults to C++11. Two lines in `platformio.ini` change that: `build_unflags = -std=gnu++11` and `build_flags = -std=gnu++17`.
- `controller.hpp` uses nothing from Arduino, Windows or Linux. CI compiles every controller the way the board would, with exceptions and run-time type information turned off.
- Putting the shared file into the firmware is still Stage 8. This stage makes sure that it can be done.

### 5.5 The one real downside

A bug in a Python controller gives an error message. **A bug in a C++ controller, such as writing past the end of an array, can crash the whole program.** An endless loop can't be cancelled either.

I'd accept this, because isolating controllers in a separate process would cost much of the speed. To reduce the risk, a checked mode (`BATHSIM_CHECKED=1`) adds the compiler's checks for bad array indexes and similar mistakes, and the docs suggest sketching new ideas in Python first. In 3c, the window should save the scenario before each run.

---

## 6. Linux and WSL now, Windows in Stage 3d

**Stage 3b supports Linux and WSL,** with `g++`. Nothing else has to be installed by hand: `uv` downloads CMake if it's missing.

**Native Windows is Stage 3d [S3b-D8],** once the Linux version is stable. To keep that step small:

- the code is standard C++17, built with CMake;
- the two things that differ on Windows, exporting and loading a controller library, are each in one place;
- no untested Windows code is written now.

Stage 3d chooses the Windows compiler (I'd recommend Microsoft's Visual Studio Build Tools, which Python for Windows is built with), adds a Windows CI job, and repeats the comparison tests there.

**nanobind connects C++ to Python [S3b-D9].** It compiles faster (§2), and is made by the author of pybind11 as its smaller successor. pybind11 is older and has more examples online. Our binding file is small, so switching later would be easy.

**CI builds and tests twice** for every pull request: once without the engine and once with it. Compiler warnings count as errors, and options that trade accuracy for speed (`-ffast-math`) stay off.

**Windows and WSL need separate clones.** `uv` keeps installed packages in `.venv` inside the project folder, and Windows and Linux can't share one. A clone inside WSL's own file system avoids that, and is faster too.

---

## 7. How we know it's right

**The rule [S3b-D10]:** on every reference scenario, all temperatures agree within **1e-9 °C** at every recorded time, all duties within 1e-9, and every DS18B20 reading is identical. From §2, ordinary last-digit differences should stay near 1e-11 °C or below, so this leaves some room while any real mistake would fail it.

If a reading does land exactly on a rounding edge, the engines could differ by one sensor step (0.0625 °C) with neither being wrong. It never happened in §2. If it does, I'll show that this is the cause before changing any scenario or tolerance.

| Test | What it proves |
|---|---|
| All existing tests pass after splitting `run_closed_loop` | The Python reference hasn't changed |
| Five reference scenarios on both engines | The engines agree, block by block |
| Scenario 2 again, with sensor noise | Noise is identical too |
| About 100 short scenarios with random blocks and parameters | Agreement isn't limited to five hand-picked cases |
| Each built-in controller: Python and C++ versions, same inputs | The two versions are the same controller |
| C++ `firmware_pid` replayed against session 2 | It still matches the real board |
| Parameter lists in Python and C++ compared | No mixed-up or missing parameter |
| Cancel, progress, a controller returning `NaN`, a `.cpp` that doesn't compile | Failures behave as they do in Python |
| `Session` during a C++ run | The rest of the program stays responsive |

**Speed target:** the 3-day recipe in under 1 s on your PC, including `SimResult`. `scripts/benchmark.py` will report it for both engines.

---

## 8. Milestones

One pull request each, as before **[S3b-D11]**. They are stacked, so each builds on the one before, and they should be merged in order.

| # | Contents | What you can try afterwards |
|---|---|---|
| M1 | `cpp/` package with almost nothing in it, the controller header, a test controller loaded at run time, CI | See it build in WSL |
| M2 | Split `run_closed_loop`. C++ loop, models, solvers, sensor, heater. `sim.engine`. Comparison tests. Controllers still in Python | Run your existing scenarios about 10 times faster |
| M3 | The three built-in controllers in C++, automatic compiling of `.cpp` files, `my_pi.cpp` | Write a C++ controller, and run 3 days in a fraction of a second |
| M4 | Random-scenario tests, benchmark, the checked mode, docs (`docs/cpp-engine.md`) | Read how it works |

**Not in Stage 3b:** native Windows (3d), any window (3c), several runs at once (5), your own models in C++ outside the engine folder, a C++ open-loop runner, changes to the firmware (8).

---

## 9. Decisions

All approved by Tommy on 25 Dec 2026, with S3b-D8 changed.

| # | Question | Recommendation |
|---|---|---|
| S3b-D1 | How do both engines get the same sensor noise? | Python draws it before the run and passes it in |
| S3b-D2 | How is the engine chosen? | `sim.engine`, with `auto` as the default: C++ if possible, otherwise Python |
| S3b-D3 | Is the engine required? | No. A separate package, installed with `uv sync --extra cpp` |
| S3b-D4 | Where are a C++ controller's parameters described? | In its own `.cpp` file |
| S3b-D5 | Who compiles it? | Python, automatically, when the file is new or edited |
| S3b-D6 | Keep the Python versions of the built-in controllers? | Yes, as the reference. New controllers need only one language |
| S3b-D7 | Number type? (was D-3b.3) | `double` everywhere, the board included |
| S3b-D8 | Windows compiler? (was D-3b.2) | Moved to Stage 3d by Tommy. Linux and WSL with `g++` first |
| S3b-D9 | Library connecting C++ to Python? (was D-3b.1) | nanobind |
| S3b-D10 | How closely must the engines agree? | 1e-9 °C, with identical DS18B20 readings |
| S3b-D11 | One pull request per milestone? | Yes |

---

## Sources

- nanobind: [supported compilers and compile times](https://nanobind.readthedocs.io/)
- Espressif: [which ESP32 chips have floating-point hardware](https://developer.espressif.com/blog/2025/10/cores_with_fpu/) (all of it is single precision)
- PlatformIO on ESP32: [switching to C++17](https://techoverflow.net/2023/09/07/how-to-use-c17-c23-with-platformio-using-esp32-arduino)
