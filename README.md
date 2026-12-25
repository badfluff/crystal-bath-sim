# crystal-bath-sim

A Python simulator for a temperature-controlled crystal-growing bath: a 1 L lidded beaker of
salt solution on a 180 W hot plate (switched by an SSR from an ESP32), inside a lidded tote,
measured by a DS18B20 probe. The simulator exists so control algorithms (bang-bang, PID,
feedforward, ...) can be designed and tuned in seconds instead of hour-long real runs, with
the goal of slow, smooth cooling ramps (0.5 to 1 °C/h) for growing single crystals.

**Status:** Stage 3b is done, so the backend is fast and ready for a front end. A scenario file describes a
whole multi-day recipe, each run is scored on how smoothly it cooled, and `Session` gives a front
end undo and background runs. An optional C++ engine runs a 3-day recipe in about 0.1 s. Next is
a window for tuning controllers live.

Docs: [scenarios and recipes](docs/scenarios.md), [metrics](docs/metrics.md),
[Session](docs/session.md), [C++ engine](docs/cpp-engine.md), [architecture](docs/architecture.md), [numerics](docs/numerics.md), the
[PWM period study](docs/heater-averaging.md) and the [model reference](docs/models/reference/README.md).

Run a 3-day recipe (15 to 30 seconds in Python, well under a second in C++), or write your own controller in
[Python](docs/scenarios.md) or [C++](docs/cpp-controllers.md):

```bash
uv run --extra plot bathsim run configs/scenarios/grow_3day.toml
```

![A 3-day cooling recipe](docs/figures/stage3_grow_3day.png)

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
| `src/bathsim/` | The library. `api.py` is the only module front ends may import. |
| `cpp/` | The [C++ engine](cpp/README.md), an optional package. |
| `tests/` | pytest suite, including physics validation and golden replays of real logs. |
| `scripts/` | Demo, benchmark, and model-reference generator. |
| `controllers/` | Your own controllers; `my_pi.py` and `my_pi.cpp` are examples to copy. |
| `configs/` | Scenarios (`configs/scenarios/`), [reference scenarios](configs/reference/README.md) for testing engines, and model parameter sets (`configs/models/<model>__<set>.toml`). |
| `data/logs/` | Raw CSV logs from the real hardware. |
| `docs/plan/` | Roadmap ([draft 2](docs/plan/crystal-bath-simulator-roadmap.md)) and stage plans. |
| `docs/models/` | Model specs: theoretical, data-driven, implementation guide, tote-air study. |
| `docs/experiments/` | Protocols for real-world tests. |
| `research/analysis/` | Throwaway scripts behind the rough model constants (not part of the package). |

## Development

Requires Linux or WSL, [uv](https://docs.astral.sh/uv/) and `g++` (`sudo apt install g++`). `uv sync` also builds the
[C++ engine](cpp/README.md).

```bash
uv sync                 # create .venv with dev tools
uv run pytest           # run tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run bathsim --help   # CLI
```

Optional extras: `uv sync --extra plot` (matplotlib), `uv sync --extra gui` (PySide6 + pyqtgraph).
