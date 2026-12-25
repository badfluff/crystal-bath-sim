# C++ engine

An optional package, `bathsim-engine`, that does the same calculations as the Python simulator, much faster. The plan is in [`docs/plan/stage-3b-plan.md`](../docs/plan/stage-3b-plan.md).

It runs on Linux and WSL, and needs `g++` 8 or newer (`sudo apt install g++`). `uv` fetches the rest.

```bash
uv sync --extra cpp     # build and install; run it again after changing a file in cpp/
uv run pytest           # includes the engine's tests once it's installed
```

A plain `uv sync` removes the engine again, and everything still works in Python.

**On Windows, use WSL,** with a clone inside its own file system (such as `~/crystal-bath-sim`). A clone shared with Windows doesn't work, because both would use the same `.venv` folder.

| Path | What |
|---|---|
| `include/bathsim/controller.hpp` | The only file a controller includes; shared with the ESP32 firmware |
| `controllers/` | The built-in controllers. [How to write your own](../docs/cpp-controllers.md) |
| `src/loop.*` | The event loop: one run from start to end |
| `src/models.*`, `src/solvers.*` | The bath models and the fixed-step solvers |
| `src/signals.hpp` | Target, surroundings and delayed heater power over time |
| `src/controller_library.*` | Loads compiled controllers |
| `src/bindings.cpp` | What Python can call |
| `../src/bathsim/cpp_engine.py` | The Python side: hands a run over and collects the results |
| `python/bathsim_engine/` | The installed Python package |
| `tests/` | Small controllers used by `tests/test_cpp_library.py` |
