"""Matplotlib helpers for scripts and notebooks. Imported lazily; the core never needs it."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bathsim.core.openloop import Trajectory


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
