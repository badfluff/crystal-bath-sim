"""Wall-clock baseline for Stage 5: open-loop runs per model, solver and step size.

Run with:  uv run python scripts/benchmark.py
"""

import time

from bathsim import api
from bathsim.core.registry import SOLVERS

CASES = [
    ("theoretical_1node", "rk4", 1.0),
    ("empirical_sopdt", "rk4", 1.0),
    ("theoretical_4node", "rk4", 1.0),
    ("theoretical_4node", "rk4", 0.25),
    ("theoretical_4node", "euler", 1.0),
]


def run(model: str, solver: str, max_step: float, hours: float) -> float:
    sol = SOLVERS.get(solver)(max_step_s=max_step)
    u = api.standard_input(180.0, 1200.0, 25.0)
    t0 = time.perf_counter()
    api.run_open_loop(
        model, api.InitialConditions.rest(20.0), u, hours * 3600, solver=sol, record_dt=1.0
    )
    return time.perf_counter() - t0


def main() -> None:
    print("| Model | Solver | max_step | 2 h run | 72 h run |")
    print("|---|---|---|---|---|")
    for model, solver, step in CASES:
        a = min(run(model, solver, step, 2) for _ in range(3))
        b = run(model, solver, step, 72)
        print(f"| {model} | {solver} | {step:g} s | {a:.2f} s | {b:.1f} s |")


if __name__ == "__main__":
    main()
