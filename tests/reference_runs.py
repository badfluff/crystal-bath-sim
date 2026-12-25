"""Runs whose results are saved in ``tests/reference_results/``, and how they are saved.

The Python engine made the saved results before it was deleted, so they are an independent check
of the C++ engine. ``uv run python tests/reference_runs.py`` makes them again. Do that only after
changing the physics on purpose: from then on they come from the C++ engine, and only guard
against accidental changes.
"""

import tomllib
from pathlib import Path

import numpy as np

from bathsim import api
from bathsim.core.scenario import Scenario

RESULTS = Path(__file__).resolve().parent / "reference_results"
CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "reference"

#: How many evenly spaced points of each array are saved.
_POINTS = 100


def scenarios() -> dict[str, Scenario]:
    """The hand-made reference scenarios, and the random ones that lie next to their results."""
    paths = [*sorted(CONFIGS.glob("*.toml")), *sorted(RESULTS.glob("random_*.toml"))]
    return {p.stem: Scenario.from_dict(tomllib.loads(p.read_text("utf-8"))) for p in paths}


def open_loop(model: str) -> api.Trajectory:
    """Four hours of changing heater power, room temperature and stirring."""
    env = api.PiecewiseConstant(
        [1000.0, 5000.0], [api.Env(24.0), api.Env(18.0, stirrer_on=False)], before=api.Env(20.0)
    )
    power = api.PiecewiseConstant([0.0, 1203.7, 9000.0], [180.0, 25.0, 60.0])
    start = api.InitialConditions.steady(35.0, 20.0)
    return api.run_open_loop(model, start, power, 4 * 3600.0, env=env, record_dt=10.0)


def _thin(values: np.ndarray) -> np.ndarray:
    return values[np.linspace(0, len(values) - 1, min(len(values), _POINTS)).astype(int)]


def closed_loop_arrays(result: api.SimResult) -> dict[str, np.ndarray]:
    """What is saved of a scenario's result."""
    out = {"counts": np.array([len(result.t), len(result.decisions["t"])])}
    for group in ("signals", "decisions", "readings"):
        for name, values in getattr(result, group).items():
            out[f"{group}.{name}"] = _thin(values)
    return out


def open_loop_arrays(tr: api.Trajectory) -> dict[str, np.ndarray]:
    """What is saved of a run with known heater power."""
    return {name: _thin(tr[name]) for name in tr.signal_names()}


def save() -> None:
    for name, scn in scenarios().items():
        np.savez_compressed(RESULTS / f"{name}.npz", **closed_loop_arrays(api.simulate(scn)))
    for entry in api.list_models():
        arrays = open_loop_arrays(open_loop(entry.name))
        np.savez_compressed(RESULTS / f"open_loop_{entry.name}.npz", **arrays)


if __name__ == "__main__":
    save()
