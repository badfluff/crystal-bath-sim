# The engine

Everything that computes what happens over time, in C++. [How it works](../docs/engine.md). It is its own package, `bathsim-engine`, so editing Python never triggers a C++ build.

It runs on Linux and WSL, and needs `g++` 8 or newer (`sudo apt install g++`). `uv` fetches the rest.

```bash
uv sync                 # build and install; run it again after changing a file in engine/
uv run pytest
```

**On Windows, use WSL,** with a clone inside its own file system (such as `~/crystal-bath-sim`). A clone shared with Windows doesn't work, because both would use the same `.venv` folder.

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
| `src/controller_library.*` | Loads compiled controllers |
| `src/bindings.cpp` | What Python can call. No other C++ file knows about Python |
| `python/bathsim_engine/` | The installed Python package |
| `../src/bathsim/engine.py` | The Python side. No other Python file talks to the engine |
