"""Stage 1 demo: three models, one open-loop input, plus a replay of real data.

Writes docs/figures/stage1_open_loop.png and docs/figures/stage1_session5_replay.png.
Run with:  uv run --extra plot python scripts/open_loop_demo.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from bathsim import api  # noqa: E402
from bathsim.plotting import plot_trajectories  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "docs" / "figures"


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    u = api.standard_input(180.0, 1200.0, 0.0)  # 20 min full power, then off
    t_end = 4 * 3600.0
    init = api.InitialConditions.rest(20.6)
    runs = {
        m: api.run_open_loop(m, init, u, t_end, record_dt=5.0)
        for m in ("theoretical_4node", "empirical_sopdt", "theoretical_1node")
    }
    plot_trajectories(
        runs,
        ("T_probe",),
        title="Open loop from rest: 180 W for 20 min, then off",
        path=FIG / "stage1_open_loop.png",
    )
    plot_trajectories(
        {"theoretical_4node": runs["theoretical_4node"]},
        ("T_plate", "T_water", "T_probe", "T_tote"),
        title="theoretical_4node: every state",
        path=FIG / "stage1_4node_states.png",
    )
    for name, tr in runs.items():
        print(f"{name:20s} peak {tr['T_probe'].max():6.2f} °C  wall {tr.meta['wall_time_s']:.3f} s")

    run = api.load_log(ROOT / "data" / "logs" / "session_5.csv").resample(1.0)
    init5 = api.InitialConditions.rest(20.62)  # room temperature fitted for session 5
    replay = {
        m: api.run_open_loop(m, init5, run.heater_input(), float(run.t_s[-1]))
        for m in ("empirical_sopdt", "theoretical_4node")
    }
    plot_trajectories(
        replay,
        ("T_probe",),
        title="Replay of session 5 (logged heater commands)",
        measured=(run.t_s, run.T_C, "measured"),
        path=FIG / "stage1_session5_replay.png",
    )
    for m, tr in replay.items():
        err = tr["T_probe"] - run.T_C
        print(f"session 5 replay {m:18s} RMS {(err**2).mean() ** 0.5:.3f} °C")


if __name__ == "__main__":
    main()
