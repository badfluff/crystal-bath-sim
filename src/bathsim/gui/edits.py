"""Changes to a scenario that involve more than one value. No Qt in here.

Each function returns ``{path: value}`` for ``Session.set_values``, so it is one undo step.
Switching a block keeps as much as possible of what the scenario did before.
"""

from __future__ import annotations

from typing import Any

from bathsim import api


def target_kind(scn: api.Scenario, kind: str) -> dict[str, Any]:
    """Another kind of target, starting where the old one did and lasting as long."""
    corners, end_h = _corners(scn)
    first, last = corners[0][1], corners[-1][1]
    hours = max(end_h, 0.1)
    if kind == "recipe":
        table: dict[str, Any] = {"segments": _as_segments(corners, hours)}
    elif kind == "points":
        table = {"t_h": [round(t, 6) for t, _ in corners], "T_C": [T for _, T in corners]}
    elif kind == "ramp":
        other = last if last != first else max(first - 5, 0)
        table = {"from_C": first, "to_C": other, "rate_C_per_h": 0.5}
    elif kind == "constant":
        table = {"T_C": first}
    else:
        other = last if last != first else min(first + 5, 100)
        table = {"from_C": first, "to_C": other, "at_s": round(hours * 1800)}
    changes: dict[str, Any] = {"setpoint": {"kind": kind, **table}}
    if kind in ("constant", "step") and scn.sim.t_end_s is None:
        changes["sim.t_end_s"] = hours * 3600  # these have no end of their own
    elif kind in ("recipe", "points", "ramp"):
        changes["sim.t_end_s"] = None
    return changes


def room_kind(scn: api.Scenario, kind: str | None) -> dict[str, Any]:
    """Another kind of room temperature, around the same value."""
    now = room_C(scn)
    if kind in (None, "constant"):
        return {"room": None, "initial.T_room": now}
    table: dict[str, Any] = {}
    if kind == "day_night":
        table = {"mean_C": now}
    elif kind == "points":
        table = {"t_h": [0, 24], "T_C": [now, now]}
    # The [room] section takes over from initial.T_room, and having both is an error.
    return {"room": {"kind": kind, **table}, "initial.T_room": None}


def start_mode(scn: api.Scenario, mode: str) -> dict[str, Any]:
    """Another way to start, with the values that it needs."""
    changes: dict[str, Any] = {
        "initial.mode": mode,
        "initial.T_probe": None,
        "initial.states": None,
        "initial.u_before_start_W": None,
    }
    if mode == "steady":
        changes["initial.T_probe"] = _corners(scn)[0][0][1]
    elif mode == "explicit":
        model = api.make_model(scn.model.name)
        states = zip(model.state_names, model.rest(room_C(scn)), strict=True)
        changes["initial.states"] = {name: float(value) for name, value in states}
        changes["initial.u_before_start_W"] = 0.0
    return changes


def model_name(scn: api.Scenario, name: str) -> dict[str, Any]:
    """Another model with its default values."""
    changes: dict[str, Any] = {"model": {"name": name}}
    if scn.initial.mode == "explicit":  # those states belong to the old model
        changes |= start_mode(scn, "rest")
    return changes


def room_C(scn: api.Scenario) -> float:
    """The room temperature at the start, or the average of a daily cycle."""
    if scn.room is None:
        return 20.0 if scn.initial.T_room is None else scn.initial.T_room
    values = {s.path: s.value for s in api.describe(scn) if s.section == "room"}
    value = values.get("room.mean_C", values.get("room.T_C"))
    if value is None:
        value = (values.get("room.T_C") or [20.0])[0]
    return value[0] if isinstance(value, list) else value


def _corners(scn: api.Scenario) -> tuple[list[tuple[float, float]], float]:
    """The target as points (hours, °C), and the length of the run. A jump has two points."""
    target = api.target_of(scn)
    if target is None:
        return [(0.0, 50.0), (4.0, 50.0)], 4.0
    end_h = (scn.sim.t_end_s or target.end_s or 4 * 3600) / 3600
    points: list[tuple[float, float]] = []
    pieces = [p for p in target.pieces() if p.t_start_s / 3600 < end_h]
    for i, piece in enumerate(pieces):
        stop = pieces[i + 1].t_start_s / 3600 if i + 1 < len(pieces) else end_h
        start = piece.t_start_s / 3600
        points.append((start, piece.T_start_C))
        points.append((stop, piece.T_start_C + piece.rate_C_per_h * (stop - start)))
    tidy = [(round(t, 9), round(T, 9)) for t, T in points]
    return [p for i, p in enumerate(tidy) if i == 0 or p != tidy[i - 1]], end_h


def _as_segments(corners: list[tuple[float, float]], hours: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for (t0, T0), (t1, T1) in zip(corners, corners[1:], strict=False):
        if t1 <= t0:
            continue
        previous = out[-1] if out else None
        starts_here = previous is None or previous["to_C"] != T0
        if T1 != T0:
            if starts_here:  # a recipe can't begin with a ramp
                out.append({"kind": "step", "to_C": T0, "duration_h": 0.01})
            rate = round(abs(T1 - T0) / (t1 - t0), 6)
            out.append({"kind": "ramp", "to_C": T1, "rate_C_per_h": rate})
        elif starts_here:
            out.append({"kind": "step", "to_C": T0, "duration_h": round(t1 - t0, 6)})
        else:
            out.append({"kind": "hold", "to_C": T0, "duration_h": round(t1 - t0, 6)})
    for segment in out:
        if segment["kind"] == "hold":
            del segment["to_C"]
    return out or [{"kind": "step", "to_C": 50.0, "duration_h": hours}]
