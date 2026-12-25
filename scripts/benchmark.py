"""How long the 3-day recipe takes to simulate and to score.

Run with:  uv run python scripts/benchmark.py
"""

import time
from pathlib import Path

from bathsim import api

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("firmware_pid", None),
    ("my_pi", ROOT / "controllers" / "my_pi.cpp"),
]


def main() -> None:
    recipe = api.load_scenario(ROOT / "configs" / "scenarios" / "grow_3day.toml")
    print("| Model | Controller | Simulation | Scores |")
    print("|---|---|---|---|")
    for model in api.MODELS.names():
        for name, file in CASES:
            controller = {"name": name} | ({"file": str(file)} if file else {})
            scn = recipe.with_value("controller", controller).with_value("model", {"name": model})
            api.validate(scn)  # compiles the controller, so that isn't timed
            runs = [api.simulate(scn) for _ in range(5)]
            best = min(r.meta["wall_time_s"] for r in runs)
            t0 = time.perf_counter()
            runs[0].metrics()
            scores = time.perf_counter() - t0
            print(f"| {model} | {name} | {best:.3f} s | {scores:.2f} s |")


if __name__ == "__main__":
    main()
