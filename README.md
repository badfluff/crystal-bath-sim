# crystal-bath-sim

A simulator for a temperature-controlled crystal-growing bath: a 1 L lidded beaker of
salt solution on a 180 W hot plate (switched by an SSR from an ESP32), inside a lidded tote,
measured by a DS18B20 probe. The simulator exists so control algorithms (bang-bang, PID,
feedforward, ...) can be designed and tuned in seconds instead of hour-long real runs, with
the goal of slow, smooth cooling ramps (0.5 to 1 °C/h) for growing single crystals.

**Status:** the backend is done and ready for a front end. A scenario file describes a whole
multi-day recipe, each run is scored on how smoothly it cooled, and `Session` gives a front end
undo and background runs. A 3-day recipe takes about 0.1 s. It runs on Linux, WSL and Windows.

The simulation itself is a C++ engine, in `engine/`. The Python package in `src/bathsim/` sets up
runs, scores them and shows them.

Docs: [scenarios and recipes](docs/scenarios.md), [writing a controller](docs/controllers.md),
[metrics](docs/metrics.md), [Session](docs/session.md), [the window](docs/gui.md), [the engine](docs/engine.md),
[architecture](docs/architecture.md), [numerics](docs/numerics.md), the
[PWM period study](docs/heater-averaging.md) and the [model reference](docs/models/reference/README.md).

Run a 3-day recipe:

```bash
uv run --extra plot bathsim run configs/scenarios/grow_3day.toml
```

![A 3-day cooling recipe](docs/figures/stage3_grow_3day.png)

Or open it in the [window](docs/gui.md):

```bash
uv run --extra gui bathsim gui configs/scenarios/grow_3day.toml
```

Or drive a model directly from Python with a known heater power:

```python
from bathsim import api

tr = api.run_open_loop(
    "theoretical_4node",
    api.InitialConditions.rest(20.6),
    api.standard_input(180, 1200, 0),
    t_end=4 * 3600,
)
tr["T_probe"], tr["T_plate"], tr["T_tote"]
```

![Open-loop demo](docs/figures/stage1_open_loop.png)

## Layout

| Path | What |
|---|---|
| `engine/` | [The engine](engine/README.md), in C++: models, solvers, sensor, heater, run loop, built-in controllers. |
| `src/bathsim/` | The Python interface. `api.py` is the only module front ends may import, and `engine.py` the only one that talks to the engine. |
| `tests/` | pytest suite, including physics validation and golden replays of real logs. |
| `scripts/` | Demo, benchmark, and model-reference generator. |
| `controllers/` | Your own controllers; `my_pi.cpp` is an example to copy. |
| `configs/` | Scenarios (`configs/scenarios/`), [reference scenarios](configs/reference/README.md) for testing, and model parameter sets (`configs/models/<model>__<set>.toml`). |
| `data/logs/` | Raw CSV logs from the real hardware. |
| `docs/plan/` | Roadmap ([draft 2](docs/plan/crystal-bath-simulator-roadmap.md)) and stage plans. |
| `docs/models/` | Model specs: theoretical, data-driven, implementation guide, tote-air study. |
| `docs/experiments/` | Protocols for real-world tests. |
| `research/analysis/` | Throwaway scripts behind the rough model constants (not part of the package). |

## Development

Requires [uv](https://docs.astral.sh/uv/) and a C++ compiler: `g++` on Linux and WSL, or Visual Studio
Build Tools on Windows ([how to install](engine/README.md)). `uv sync` also builds the C++ engine.

```bash
uv sync                 # create .venv with dev tools
uv run pytest           # run tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run bathsim --help   # CLI
```

Optional extras: `uv sync --extra plot` (matplotlib), `uv sync --extra gui` (PySide6 + pyqtgraph).
