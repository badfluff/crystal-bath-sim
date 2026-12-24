"""Stage 2 demo: the first closed-loop runs.

Writes docs/figures/stage2_step.png and docs/figures/stage2_ramp.png.
Run with:  uv run --extra plot python scripts/closed_loop_demo.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402

from bathsim import api  # noqa: E402
from bathsim.plotting import plot_closed_loop  # noqa: E402
from bathsim.profiles.setpoints import Ramp  # noqa: E402

FIG = Path(__file__).resolve().parents[1] / "docs" / "figures"
MODEL = "empirical_sopdt"


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)

    start = api.InitialConditions.rest(20.6)
    step = {
        "bang-bang": api.run_closed_loop(MODEL, "bang_bang", 50.0, start, 4 * 3600),
        "firmware PID": api.run_closed_loop(MODEL, "firmware_pid", 50.0, start, 4 * 3600),
    }
    plot_closed_loop(
        step, title="Simulated heating from 20.6 °C to 50 °C", path=FIG / "stage2_step.png"
    )
    for name, r in step.items():
        T, last = r["T_probe"], r.t >= 3 * 3600
        print(
            f"step  {name:13s} peak {T.max():.2f} °C, "
            f"last hour {T[last].min():.2f} to {T[last].max():.2f} °C, "
            f"{r.meta['wall_time_s']:.2f} s to run"
        )

    ramp = Ramp(from_C=50, to_C=46, rate_C_per_h=0.5, start_s=3600)
    steady = api.InitialConditions.steady(50.0, 20.6)
    cooling = {
        "bang-bang": api.run_closed_loop(MODEL, "bang_bang", ramp, steady, 9 * 3600),
        "firmware PID": api.run_closed_loop(MODEL, "firmware_pid", ramp, steady, 9 * 3600),
    }
    plot_closed_loop(
        cooling, title="Simulated cooling at 0.5 °C per hour", path=FIG / "stage2_ramp.png"
    )
    for name, r in cooling.items():
        q = (r.t >= 3 * 3600) & (r.t <= 9 * 3600)
        e = r["T_probe"][q] - r["setpoint"][q]
        rate = np.polyfit(r.t[q] / 3600, r["T_probe"][q], 1)[0]
        print(f"ramp  {name:13s} error {e.min():+.3f} to {e.max():+.3f} °C, mean rate {rate:.3f}")


if __name__ == "__main__":
    main()
