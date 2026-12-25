"""How long both engines take for the 3-day recipe, with controllers in both languages.

Run with:  uv run --extra cpp python scripts/engine_benchmark.py
"""

import time
from pathlib import Path

from bathsim import api

ROOT = Path(__file__).resolve().parents[1]
CASES = [("python", "py"), ("python", "cpp"), ("cpp", "py"), ("cpp", "cpp")]
LANGUAGE = {"py": "Python", "cpp": "C++"}


def main() -> None:
    recipe = api.load_scenario(ROOT / "configs" / "scenarios" / "grow_3day.toml")
    print("| Engine | Controller | Simulation | Scores |")
    print("|---|---|---|---|")
    for engine, language in CASES:
        file = str(ROOT / "controllers" / f"my_pi.{language}")
        scn = recipe.with_value("controller", {"name": "my_pi", "file": file})
        scn = scn.with_value("sim.engine", engine)
        api.validate(scn)  # compiles the controller, so that isn't timed
        runs = [api.simulate(scn) for _ in range(5 if engine == "cpp" else 1)]
        best = min(r.meta["wall_time_s"] for r in runs)
        t0 = time.perf_counter()
        runs[0].metrics()
        scores = time.perf_counter() - t0
        name = "C++" if engine == "cpp" else "Python"
        print(f"| {name} | {LANGUAGE[language]} | {best:.2f} s | {scores:.2f} s |")


if __name__ == "__main__":
    main()
