# crystal-bath-sim

A Python simulator for a temperature-controlled crystal-growing bath: a 1 L lidded beaker of
salt solution on a 180 W hot plate (switched by an SSR from an ESP32), inside a lidded tote,
measured by a DS18B20 probe. The simulator exists so control algorithms (bang-bang, PID,
feedforward, ...) can be designed and tuned in seconds instead of hour-long real runs, with
the goal of slow, smooth cooling ramps (0.5 to 1 °C/h) for growing single crystals.

**Status:** Stage 0 (project skeleton). See the roadmap for what comes next.

## Layout

| Path | What |
|---|---|
| `src/bathsim/` | The library. `api.py` is the only module front ends may import. |
| `tests/` | pytest suite (physics validation tests start in Stage 1). |
| `configs/` | Scenarios and model parameter sets (`configs/models/<model>__<set>.toml`). |
| `data/logs/` | Raw CSV logs from the real hardware. |
| `docs/plan/` | Roadmap ([draft 2](docs/plan/crystal-bath-simulator-roadmap.md)) and stage plans. |
| `docs/models/` | Model specs: theoretical, data-driven, implementation guide, tote-air study. |
| `docs/experiments/` | Protocols for real-world tests. |
| `research/analysis/` | Throwaway scripts behind the rough model constants (not part of the package). |

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                 # create .venv with dev tools
uv run pytest           # run tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run bathsim --help   # CLI
```

Optional extras: `uv sync --extra plot` (matplotlib), `uv sync --extra gui` (PySide6 + pyqtgraph).
