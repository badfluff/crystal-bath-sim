"""Matplotlib helpers for scripts and notebooks. Imported lazily; the core never needs it."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bathsim.core.closedloop import SimResult
from bathsim.core.openloop import Trajectory

#: Line colors in fixed order (checked for color-blind separation), and text/grid grays.
SERIES = ("#257de0", "#f47230", "#00b894")
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"


def plot_trajectories(
    runs: Mapping[str, Trajectory],
    signals: tuple[str, ...] = ("T_probe",),
    *,
    title: str = "",
    measured: tuple | None = None,
    path: str | Path | None = None,
):
    """Plot temperatures of several runs over time (hours), with heater power underneath.

    Args:
        runs: Label -> trajectory.
        signals: Signals to draw for each run (missing ones are skipped).
        title: Figure title.
        measured: Optional ``(t_s, T_C, label)`` to overlay real data.
        path: Save the figure here if given.
    """
    import matplotlib.pyplot as plt

    fig, (ax_t, ax_u) = plt.subplots(
        2, 1, figsize=(10, 6.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]}
    )
    styles = ["-", "--", ":", "-."]
    for i, (label, tr) in enumerate(runs.items()):
        h = tr.t / 3600.0
        for sig in signals:
            if sig in tr.outputs or sig in tr.states:
                ax_t.plot(
                    h, tr[sig], styles[signals.index(sig) % 4], label=f"{label}: {sig}", zorder=3
                )
        if i == 0:
            ax_u.step(h, tr.u_applied_W, where="post", color="0.3", label="heater (applied)")
    if measured is not None:
        t_s, T, lab = measured
        ax_t.plot(t_s / 3600.0, T, "-", lw=4, color="0.75", label=lab, zorder=1)
    ax_t.set_ylabel("Temperature (°C)")
    ax_t.grid(alpha=0.3)
    ax_t.legend(fontsize=8, frameon=False, ncol=2)
    ax_u.set_ylabel("Heater (W)")
    ax_u.set_xlabel("Time (h)")
    ax_u.grid(alpha=0.3)
    if title:
        fig.suptitle(title)
    fig.tight_layout()
    if path is not None:
        fig.savefig(path, dpi=130)
    return fig


def plot_closed_loop(
    runs: Mapping[str, SimResult],
    *,
    title: str = "",
    signal: str = "T_probe",
    path: str | Path | None = None,
):
    """Plot temperature against target, with the duty of each run underneath.

    Args:
        runs: Label -> result, at most three. The target is taken from the first run.
        title: Figure title.
        signal: Temperature to draw (the true probe temperature by default, not the reading).
        path: Save the figure here if given.
    """
    import matplotlib.pyplot as plt

    if not 1 <= len(runs) <= len(SERIES):
        raise ValueError(f"give 1 to {len(SERIES)} runs, got {len(runs)}")
    fig, axes = plt.subplots(
        1 + len(runs),
        1,
        figsize=(9, 4 + 1.2 * len(runs)),
        sharex=True,
        gridspec_kw={"height_ratios": [3.2] + [1] * len(runs)},
        layout="constrained",
    )
    ax_t = axes[0]
    first = next(iter(runs.values()))
    ax_t.plot(
        first.t / 3600, first["setpoint"], color=MUTED, lw=1.5, ls=(0, (6, 4)), label="target"
    )
    for (label, r), color, ax in zip(runs.items(), SERIES, axes[1:], strict=False):
        ax_t.plot(r.t / 3600, r[signal], color=color, lw=2, label=label)
        ax.step(r.decisions["t"] / 3600, 100 * r.decisions["duty"], where="post", color=color, lw=1)
        ax.set_ylim(-5, 105)
        ax.set_yticks([0, 50, 100])
        ax.set_ylabel("Duty (%)", color=MUTED)
        if len(runs) > 1:
            ax.set_title(label, loc="left", fontsize=9, color=INK)
    ax_t.set_ylabel("Temperature (°C)", color=MUTED)
    ax_t.legend(frameon=False, fontsize=9, labelcolor=INK)
    axes[-1].set_xlabel("Time (h)", color=MUTED)
    for ax in axes:
        ax.grid(color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(colors=MUTED, length=0)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.margins(x=0.01)
    if title:
        fig.suptitle(title, x=0.01, ha="left", color=INK, fontsize=12)
    if path is not None:
        fig.savefig(path, dpi=130)
    return fig
