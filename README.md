# crystal-bath-sim

A Python simulator for a temperature-controlled crystal-growing bath: a 1 L lidded beaker of
salt solution on a 180 W hot plate (switched by an SSR from an ESP32), inside a lidded tote,
measured by a DS18B20 probe. The simulator exists so control algorithms (bang-bang, PID,
feedforward, ...) can be designed and tuned in seconds instead of hour-long real runs, with
the goal of slow, smooth cooling ramps (0.5 to 1 °C/h) for growing single crystals.

**Status:** Stage 2 is done: controllers drive the simulated bath in closed loop. With the real
gains, the simulator predicts the 5 °C overshoot of a logged run to within 0.5 °C. See
[architecture](docs/architecture.md), [numerics](docs/numerics.md), the
[metrics](docs/metrics.md), the
[PWM period study](docs/heater-averaging.md) and the [model reference](docs/models/reference/README.md).

Run a scenario, or [write your own controller](docs/scenarios.md):

```bash
uv run --extra plot bathsim run configs/scenarios/heat_to_50.toml
```

![Bang-bang and the firmware PID](docs/figures/stage2_step.png)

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
| `tests/` | pytest suite, including physics validation and golden replays of real logs. |
| `scripts/` | Demo, benchmark, and model-reference generator. |
| `controllers/` | Your own controllers; `my_pi.py` is an example to copy. |
| `configs/` | Scenarios (`configs/scenarios/`) and model parameter sets (`configs/models/<model>__<set>.toml`). |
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
