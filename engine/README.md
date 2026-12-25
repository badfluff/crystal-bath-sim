# The engine

Everything that computes what happens over time, in C++. [How it works](../docs/engine.md). It is its own package, `bathsim-engine`, so editing Python never triggers a C++ build.

It runs on Linux, WSL and native Windows. It needs a C++ compiler, and `uv` fetches the rest.

```bash
uv sync                 # build and install; run it again after changing a file in engine/
uv run pytest
```

**Linux and WSL:** `g++` 8 or newer (`sudo apt install g++`).

**Windows** (64-bit Intel or AMD): Visual Studio Build Tools, which is free. In PowerShell:

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
```

Then open a new PowerShell window, clone the repository and run the two commands above. A normal PowerShell window is enough, because the compiler is found automatically.

**Using both Windows and WSL?** Make a separate clone for each, the WSL one inside its own file system (such as `~/crystal-bath-sim`). They can't share one, because both would use the same `.venv` folder.

| Path | What |
|---|---|
| `include/bathsim/controller.hpp` | The only file a controller includes; shared with the ESP32 firmware |
| `controllers/` | The built-in controllers. [How to write your own](../docs/controllers.md) |
| `src/models/`, `src/models.*` | The bath models, and the list of them |
| `src/solvers.*`, `src/sensor.*`, `src/heater.*` | The other blocks of a run |
| `src/blocks.hpp` | How a block describes its parameters |
| `src/loop.*` | The closed loop: one run from start to end |
| `src/open_loop.*` | A run with known heater power |
| `src/analysis.*` | Steady states and linearization |
| `src/signals.hpp` | Target, surroundings and delayed heater power over time |
| `src/controller_library.*` | Loads compiled controllers. The only C++ source that differs between Windows and Linux |
| `src/bindings.cpp` | What Python can call. No other C++ file knows about Python |
| `python/bathsim_engine/` | The installed Python package |
| `../src/bathsim/engine.py` | The Python side. No other Python file talks to the engine |
