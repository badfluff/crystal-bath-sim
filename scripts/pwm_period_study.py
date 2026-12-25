"""How the PWM period affects control, and whether averaging the heater is safe.

Prints the tables in docs/heater-averaging.md and writes docs/figures/stage2_pwm_period.png.
Takes about two minutes on four cores.
Run with:  uv run --extra plot python scripts/pwm_period_study.py
"""

from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

import numpy as np

from bathsim import api
from bathsim.actuators.heater import Averaged, HeaterParams, SlowPWM
from bathsim.controllers.basic import ConstantDuty, ConstantDutyParams
from bathsim.controllers.firmware_pid import FirmwarePID
from bathsim.profiles.setpoints import Ramp

FIG = Path(__file__).resolve().parents[1] / "docs" / "figures" / "stage2_pwm_period.png"
MODELS = ("empirical_sopdt", "empirical_fopdt", "theoretical_4node")
PERIODS = (2, 5, 10, 20, 30, 60, 120)
ACTUATORS = {"averaged": Averaged, "slow_pwm": SlowPWM}
GAINS = ("default", "session2_2026-07-15")
ROOM = 20.6
HOUR = 3600.0
#: Shortest on-time of a zero-crossing relay on 60 Hz mains: half a cycle.
HALF_CYCLE_S = 1 / 120


class RoundedPID(FirmwarePID):
    """The firmware PID with its duty rounded to whole mains half-cycles of a 2 s period."""

    def update(self, ctx):
        step = HALF_CYCLE_S / 2.0
        return round(super().update(ctx) / step) * step


def controller(kind: str):
    if kind == "half":
        return ConstantDuty(ConstantDutyParams(duty=0.5))
    if kind == "rounded":
        return RoundedPID()
    if kind == "default":
        return FirmwarePID()
    return FirmwarePID(api.find_param_set("firmware_pid", kind).params)


def run(case: tuple) -> dict:
    """One closed-loop run. ``case`` is (job, controller kind, model, actuator, period)."""
    job, kind, model, actuator, period = case
    target, start, t_end = 50.0, api.InitialConditions.rest(ROOM), 3 * HOUR
    if job == "ramp":
        target = Ramp(from_C=50, to_C=46, rate_C_per_h=0.5, start_s=0.5 * HOUR)
        start, t_end = api.InitialConditions.steady(50.0, ROOM), 6 * HOUR
    r = api.run_closed_loop(
        model,
        controller(kind),
        target,
        start,
        t_end,
        actuator=ACTUATORS[actuator](HeaterParams(period_s=period)),
        record_dt=0.25 if job == "open" else 1.0,
    )
    return {
        "t": r.t,
        "T": r["T_probe"],
        "error": r["T_probe"] - r["setpoint"],
        "wall": r.meta["wall_time_s"],
    }


def table(title: str, rows: list[tuple[str, list[str]]]) -> None:
    print(f"\n{title}\n\n| Period | " + " | ".join(f"{p} s" for p in PERIODS) + " |")
    print("|---" * (len(PERIODS) + 1) + "|")
    for name, cells in rows:
        print(f"| {name} | " + " | ".join(cells) + " |")


def main() -> None:
    cases = [("open", "half", *c) for c in product(MODELS, ACTUATORS, PERIODS)]
    cases += list(product(("heat", "ramp"), GAINS, MODELS, ACTUATORS, PERIODS))
    cases += list(product(("ramp",), ("rounded",), MODELS, ("slow_pwm",), (2,)))
    with ProcessPoolExecutor() as pool:
        res = dict(zip(cases, pool.map(run, cases), strict=True))

    def gap(job, kind, model, period):
        a, b = (res[job, kind, model, act, period]["T"] for act in ACTUATORS)
        return np.abs(a - b).max()

    def peak(kind, model, act, period):
        return res["heat", kind, model, act, period]["T"].max()

    def ramp_rms(kind, model, act, period):
        r = res["ramp", kind, model, act, period]
        return np.sqrt((r["error"][r["t"] >= 3 * HOUR] ** 2).mean())

    def peak_difference(kind, model, period):
        return abs(peak(kind, model, "averaged", period) - peak(kind, model, "slow_pwm", period))

    def worst(f, kind, *act):
        return [f"{max(f(kind, m, *act, p) for m in MODELS):.3f}" for p in PERIODS]

    def heating_gap(kind, model, period):
        return gap("heat", kind, model, period)

    table(
        "Largest gap at a fixed 50 % duty (°C)",
        [(m, [f"{gap('open', 'half', m, p):.3f}" for p in PERIODS]) for m in MODELS],
    )
    for kind in GAINS:
        rows = [
            ("Largest gap at any moment, heating", worst(heating_gap, kind)),
            ("Difference in peak", worst(peak_difference, kind)),
        ]
        rows += [(f"Peak, {act}", worst(peak, kind, act)) for act in ACTUATORS]
        rows += [(f"Ramp RMS error, {act}", worst(ramp_rms, kind, act)) for act in ACTUATORS]
        table(f"{kind} gains, worst of the {len(MODELS)} models (°C)", rows)
    print("\nRamp RMS error at 2 s, duty rounded to half-cycles vs exact (°C)")
    for m in MODELS:
        a, b = ramp_rms("rounded", m, "slow_pwm", 2), ramp_rms("default", m, "slow_pwm", 2)
        print(f"  {m:18s} {a:.3f} vs {b:.3f}")
    for act in ACTUATORS:
        wall = np.mean([res["heat", "default", m, act, 2]["wall"] for m in MODELS[:2]])
        print(f"Time to simulate 3 h at a 2 s period, {act}: {wall:.2f} s")
    plot(res, ramp_rms)


def plot(res, ramp_rms) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from bathsim.plotting import GRID, INK, MUTED, SERIES

    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.4), layout="constrained")
    for color, m in zip(SERIES, MODELS, strict=True):
        y = [ramp_rms("default", m, "slow_pwm", p) for p in PERIODS]
        left.plot(PERIODS, y, "o-", color=color, lw=2, ms=7, label=m)
    left.set_xscale("log")
    left.set_xticks(PERIODS, [str(p) for p in PERIODS])
    left.minorticks_off()
    left.set_ylim(0)
    left.set_xlabel("PWM period (s)", color=MUTED)
    left.set_title(
        "RMS error on a 0.5 °C/h ramp, default gains (°C)", loc="left", fontsize=10, color=INK
    )
    left.legend(frameon=False, fontsize=9, labelcolor=INK)

    names = ("default gains", "session 2 gains")
    for color, kind, name in zip(SERIES, GAINS, names, strict=False):
        r = res["ramp", kind, "empirical_sopdt", "slow_pwm", 2]
        right.plot(r["t"] / HOUR, r["error"], color=color, lw=1.6, label=name)
    right.set_xlabel("Time (h)", color=MUTED)
    right.set_title(
        "Error during the ramp, 2 s period, empirical_sopdt (°C)",
        loc="left",
        fontsize=10,
        color=INK,
    )
    right.legend(frameon=False, fontsize=9, labelcolor=INK, loc="upper left")
    for ax in (left, right):
        ax.grid(color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(colors=MUTED, length=0)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
    fig.savefig(FIG, dpi=130)


if __name__ == "__main__":
    main()
