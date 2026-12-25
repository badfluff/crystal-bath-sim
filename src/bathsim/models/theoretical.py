"""Physics models: lumped thermal RC networks of the hot plate, beaker and tote.

``theoretical_4node`` (default physics model) — beaker on the hot plate inside a closed tote::

    P_stir   = P_stir_W if env.stirrer_on else 0
    Q_pw     = (T_plate − T_water) / R_plate_water
    Q_pt     = (T_plate − T_tote)  / R_plate_tote
    Q_wt     = (T_water − T_tote)  / R_water_tote
    Q_rad    = eps·σ·A_rad·((T_water+273.15)⁴ − (T_tote+273.15)⁴)   if radiation == "explicit"
    Q_evap   = k_evap · (p_sat(T_water) − rh_surround · p_sat(T_tote))   # net evaporation
    Q_tr     = (T_tote − T_room) / R_tote_room

    C_plate · dT_plate/dt = u − Q_pw − Q_pt
    C_water · dT_water/dt = Q_pw − Q_wt − Q_rad − Q_evap + P_stir
    tau_probe · dT_probe/dt = T_water − T_probe
    C_tote  · dT_tote/dt  = Q_wt + Q_rad + Q_evap + Q_pt − Q_tr

Evaporated heat condenses inside the tote, so it reappears in the tote equation. Evaporation
is net: with saturated surroundings (``rh_surround = 1``) it stops when water and tote are at
the same temperature, so the bath settles exactly at ambient.

``theoretical_3node`` — the same beaker and plate on an open bench: ``T_tote`` is replaced by
``T_room`` everywhere and the tote equation is removed.

Think of it as a circuit: temperature = voltage, heat flow = current, heat capacity =
capacitor, thermal resistance = resistor, heater = current source, room = voltage source.

See docs/models/model-implementation-guide.md sections 2.1-2.2 and model-A-theoretical.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from bathsim.core.model import ContinuousModel, Env, InitialConditions
from bathsim.core.params import ParamsBase, option, param
from bathsim.core.registry import register_model

SIGMA = 5.670e-8  # Stefan-Boltzmann constant, W/(m²·K⁴)
KELVIN = 273.15
_FP = "first principles, model-A §4"


def p_sat_kPa(T: float) -> float:
    """Saturation vapor pressure of water (Magnus formula), kPa, T in °C."""
    return 0.61094 * math.exp(17.625 * T / (T + 243.04))


def dp_sat_dT(T: float) -> float:
    """Derivative of :func:`p_sat_kPa` with respect to T, kPa/K."""
    return p_sat_kPa(T) * 17.625 * 243.04 / (T + 243.04) ** 2


# ------------------------------------------------------------------------------------------
# Parameters
# ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _CommonPhysicsParams(ParamsBase):
    V_water_L: float = param(1.0, unit="L", min=0.2, max=2.0, doc="Liquid volume", source=_FP)
    rho_liquid_kg_per_L: float = param(
        1.0, unit="kg/L", min=0.9, max=1.6, doc="Density (salt solutions are denser)", source=_FP
    )
    c_liquid_J_per_kgK: float = param(
        4186,
        unit="J/(kg·K)",
        min=2500,
        max=4200,
        doc="Specific heat (solutions are lower)",
        source=_FP,
    )
    C_beaker_J_per_K: float = param(
        210, unit="J/K", min=0, max=600, doc="Glass beaker + stir bar", source=_FP
    )
    C_plate_J_per_K: float = param(
        500, unit="J/K", min=100, max=2000, doc="Plate top + element", source=_FP
    )
    R_plate_water_K_per_W: float = param(
        0.4, unit="K/W", min=0.05, max=2.0, doc="Plate -> glass bottom -> water", source=_FP
    )
    tau_probe_s: float = param(10, unit="s", min=0.5, max=60, doc="Probe thermal lag", source=_FP)
    P_stir_W: float = param(2.0, unit="W", min=0, max=10, doc="Stirrer heat into water", source=_FP)
    k_evap_W_per_kPa: float = param(
        0.02, unit="W/kPa", min=0, max=3.0, doc="Evaporation (lidded ~0.02, open ~1-2)", source=_FP
    )
    rh_surround: float = param(
        1.0,
        unit="",
        min=0,
        max=1,
        doc="Relative humidity of the surroundings (tote air, or room for 3-node)",
        source="model guide 2.1 (net evaporation)",
    )
    eps: float = param(
        0.9, unit="", min=0, max=1, doc="Emissivity (explicit radiation only)", source=_FP
    )
    A_rad_m2: float = param(
        0.047, unit="m²", min=0, max=0.2, doc="Radiating area, beaker side + top", source=_FP
    )
    radiation: str = option(
        "lumped",
        choices=("lumped", "explicit"),
        doc="lumped: radiation folded into the wall resistance; explicit: T⁴ law",
    )

    @property
    def C_water_J_per_K(self) -> float:
        """Water + beaker heat capacity (derived from volume, density, specific heat)."""
        return (
            self.V_water_L * self.rho_liquid_kg_per_L * self.c_liquid_J_per_kgK
            + self.C_beaker_J_per_K
        )


@dataclass(frozen=True)
class Theoretical4NodeParams(_CommonPhysicsParams):
    C_tote_J_per_K: float = param(
        3000,
        unit="J/K",
        min=500,
        max=20000,
        doc="Tote air + inner walls + plate base",
        log=True,
        source=_FP,
    )
    R_plate_tote_K_per_W: float = param(
        3.0, unit="K/W", min=0.5, max=20, doc="Plate rim/housing -> tote air", source=_FP
    )
    R_water_tote_K_per_W: float = param(
        2.0, unit="K/W", min=0.5, max=10, doc="Beaker walls + lid -> tote air", source=_FP
    )
    R_tote_room_K_per_W: float = param(
        0.4, unit="K/W", min=0.05, max=3.0, doc="Tote walls -> room", source=_FP
    )


@dataclass(frozen=True)
class Theoretical3NodeParams(_CommonPhysicsParams):
    R_plate_room_K_per_W: float = param(
        3.0, unit="K/W", min=0.5, max=20, doc="Plate rim/housing -> room", source=_FP
    )
    R_water_room_K_per_W: float = param(
        2.0, unit="K/W", min=0.5, max=10, doc="Beaker walls + lid -> room", source=_FP
    )


# ------------------------------------------------------------------------------------------
# Shared physics
# ------------------------------------------------------------------------------------------


def _q_rad(p: _CommonPhysicsParams, T_w: float, T_amb: float) -> float:
    if p.radiation != "explicit":
        return 0.0
    return p.eps * SIGMA * p.A_rad_m2 * ((T_w + KELVIN) ** 4 - (T_amb + KELVIN) ** 4)


def _dq_rad(p: _CommonPhysicsParams, T: float) -> float:
    """d(Q_rad)/dT for one side, at temperature T (°C)."""
    if p.radiation != "explicit":
        return 0.0
    return 4.0 * p.eps * SIGMA * p.A_rad_m2 * (T + KELVIN) ** 3


def _q_evap(p: _CommonPhysicsParams, T_w: float, T_amb: float) -> float:
    """Net evaporative heat loss: k_evap · (p_sat(T_w) − rh · p_sat(T_amb))."""
    return p.k_evap_W_per_kPa * (p_sat_kPa(T_w) - p.rh_surround * p_sat_kPa(T_amb))


def _water_losses(p: _CommonPhysicsParams, T_w: float, T_amb: float, R_w_amb: float) -> float:
    """Heat leaving the water to its surroundings at T_amb (walls + radiation + evaporation)."""
    return (T_w - T_amb) / R_w_amb + _q_rad(p, T_w, T_amb) + _q_evap(p, T_w, T_amb)


#: Coldest surroundings (°C) the steady-state search may try. The formula in :func:`p_sat_kPa`
#: breaks down at -243 °C.
_COLDEST_C = -200.0


def _bracket(f, lowest: float, start: float = 500.0, limit: float = 1e5) -> tuple[float, float]:
    """Bracket [-w, w] where ``f`` changes sign (residuals here are increasing).

    The lower end never goes below ``lowest``.
    """
    w = start
    while w <= limit:
        low = max(-w, lowest)
        if f(low) < 0 < f(w):
            return low, w
        w *= 2
    raise ValueError("hold_power: no steady state found within ±1e5 W")


class _PhysicsBase(ContinuousModel):
    env_inputs = ("T_room", "stirrer_on")
    linear_inputs = ("u_heater_W", "T_room", "P_stir_W")

    @staticmethod
    def _p_stir(env: Env, p) -> float:
        return p.P_stir_W if env.stirrer_on else 0.0


# ------------------------------------------------------------------------------------------
# 4-node model
# ------------------------------------------------------------------------------------------


@register_model(
    "theoretical_4node",
    description=(
        "Default physics model. Full lumped energy balance for the beaker-on-hot-plate-"
        "inside-a-closed-tote setup."
    ),
    default_param_set="first_principles",
    family="physics",
)
class Theoretical4Node(_PhysicsBase):
    Params = Theoretical4NodeParams
    state_names = ("T_plate", "T_water", "T_probe", "T_tote")
    output_names = ("T_probe", "T_water", "T_plate", "T_tote", "P_loss_W", "P_into_water_W")

    def derivatives(self, t, x, u_heater_W, env: Env, p: Theoretical4NodeParams):
        Tp, Tw, Ts, Tt = float(x[0]), float(x[1]), float(x[2]), float(x[3])
        q_pw = (Tp - Tw) / p.R_plate_water_K_per_W
        q_pt = (Tp - Tt) / p.R_plate_tote_K_per_W
        q_wt = (Tw - Tt) / p.R_water_tote_K_per_W
        q_rad = _q_rad(p, Tw, Tt)
        q_evap = _q_evap(p, Tw, Tt)
        q_tr = (Tt - env.T_room) / p.R_tote_room_K_per_W
        p_stir = self._p_stir(env, p)
        return np.array(
            [
                (u_heater_W - q_pw - q_pt) / p.C_plate_J_per_K,
                (q_pw - q_wt - q_rad - q_evap + p_stir) / p.C_water_J_per_K,
                (Tw - Ts) / p.tau_probe_s,
                (q_wt + q_rad + q_evap + q_pt - q_tr) / p.C_tote_J_per_K,
            ]
        )

    def outputs(self, x, env: Env, p: Theoretical4NodeParams):
        Tp, Tw, Ts, Tt = (float(v) for v in x)
        return {
            "T_probe": Ts,
            "T_water": Tw,
            "T_plate": Tp,
            "T_tote": Tt,
            "P_loss_W": _water_losses(p, Tw, Tt, p.R_water_tote_K_per_W),
            "P_into_water_W": (Tp - Tw) / p.R_plate_water_K_per_W,
        }

    def _steady(self, T_w: float, T_room: float, p: Theoretical4NodeParams, stir: bool = True):
        """Steady state with T_water = T_probe = T_w. Returns (u, T_plate, T_tote)."""
        p_stir = p.P_stir_W if stir else 0.0

        def plate_of(u: float) -> tuple[float, float]:
            # Total balance: everything that goes in leaves through the tote walls.
            Tt = T_room + (u + p_stir) * p.R_tote_room_K_per_W
            q_pw = _water_losses(p, T_w, Tt, p.R_water_tote_K_per_W) - p_stir
            return T_w + q_pw * p.R_plate_water_K_per_W, Tt

        def residual(u: float) -> float:
            Tp, Tt = plate_of(u)
            return u - (Tp - T_w) / p.R_plate_water_K_per_W - (Tp - Tt) / p.R_plate_tote_K_per_W

        # The heater power at which plate_of() would put the tote at _COLDEST_C.
        lowest = (_COLDEST_C - T_room) / p.R_tote_room_K_per_W - p_stir
        u = brentq(residual, *_bracket(residual, lowest), xtol=1e-12, maxiter=200)
        Tp, Tt = plate_of(u)
        return u, Tp, Tt

    def hold_power(self, T_probe: float, T_room: float, p: Theoretical4NodeParams) -> float:
        """Heater watts holding ``T_probe`` in steady state (stirrer on)."""
        return self._steady(T_probe, T_room, p)[0]

    def initial_state(self, p, init: InitialConditions):
        if init.mode == "rest":
            return np.full(4, init.T_room)
        if init.mode == "steady":
            T = float(init.T_probe)
            _, Tp, Tt = self._steady(T, init.T_room, p)
            return np.array([Tp, T, T, Tt])
        return self.explicit_state(init)

    def linearize(self, x_op, p: Theoretical4NodeParams):
        """Jacobian about ``x_op``. Exact when radiation is lumped and k_evap is 0."""
        _, Tw, _, Tt = (float(v) for v in x_op)
        Cp, Cw, Ct = p.C_plate_J_per_K, p.C_water_J_per_K, p.C_tote_J_per_K
        g_pw, g_pt = 1 / p.R_plate_water_K_per_W, 1 / p.R_plate_tote_K_per_W
        g_wt, g_tr = 1 / p.R_water_tote_K_per_W, 1 / p.R_tote_room_K_per_W
        r_w, r_t = _dq_rad(p, Tw), _dq_rad(p, Tt)  # dQrad/dTw and -dQrad/dTt
        e_w = p.k_evap_W_per_kPa * dp_sat_dT(Tw)  # dQevap/dTw
        e_t = p.k_evap_W_per_kPa * p.rh_surround * dp_sat_dT(Tt)  # -dQevap/dTt
        A = np.array(
            [
                [-(g_pw + g_pt) / Cp, g_pw / Cp, 0.0, g_pt / Cp],
                [g_pw / Cw, -(g_pw + g_wt + r_w + e_w) / Cw, 0.0, (g_wt + r_t + e_t) / Cw],
                [0.0, 1 / p.tau_probe_s, -1 / p.tau_probe_s, 0.0],
                [
                    g_pt / Ct,
                    (g_wt + r_w + e_w) / Ct,
                    0.0,
                    -(g_wt + r_t + e_t + g_pt + g_tr) / Ct,
                ],
            ]
        )
        B = np.array(
            [
                [1 / Cp, 0.0, 0.0],
                [0.0, 0.0, 1 / Cw],
                [0.0, 0.0, 0.0],
                [0.0, g_tr / Ct, 0.0],
            ]
        )
        C = np.array([[0.0, 0.0, 1.0, 0.0]])
        D = np.zeros((1, 3))
        return A, B, C, D


# ------------------------------------------------------------------------------------------
# 3-node model
# ------------------------------------------------------------------------------------------


@register_model(
    "theoretical_3node",
    description=(
        "Same beaker and plate on an open bench: they lose heat to the room directly (no "
        "tote). Also shows how much the tote matters."
    ),
    default_param_set="first_principles",
    family="physics",
)
class Theoretical3Node(_PhysicsBase):
    Params = Theoretical3NodeParams
    state_names = ("T_plate", "T_water", "T_probe")
    output_names = ("T_probe", "T_water", "T_plate", "P_loss_W", "P_into_water_W")

    def derivatives(self, t, x, u_heater_W, env: Env, p: Theoretical3NodeParams):
        Tp, Tw, Ts = float(x[0]), float(x[1]), float(x[2])
        Tr = env.T_room
        q_pw = (Tp - Tw) / p.R_plate_water_K_per_W
        q_pr = (Tp - Tr) / p.R_plate_room_K_per_W
        q_loss = _water_losses(p, Tw, Tr, p.R_water_room_K_per_W)
        return np.array(
            [
                (u_heater_W - q_pw - q_pr) / p.C_plate_J_per_K,
                (q_pw - q_loss + self._p_stir(env, p)) / p.C_water_J_per_K,
                (Tw - Ts) / p.tau_probe_s,
            ]
        )

    def outputs(self, x, env: Env, p: Theoretical3NodeParams):
        Tp, Tw, Ts = (float(v) for v in x)
        return {
            "T_probe": Ts,
            "T_water": Tw,
            "T_plate": Tp,
            "P_loss_W": _water_losses(p, Tw, env.T_room, p.R_water_room_K_per_W),
            "P_into_water_W": (Tp - Tw) / p.R_plate_water_K_per_W,
        }

    def _steady(self, T_w: float, T_room: float, p: Theoretical3NodeParams, stir: bool = True):
        p_stir = p.P_stir_W if stir else 0.0
        q_pw = _water_losses(p, T_w, T_room, p.R_water_room_K_per_W) - p_stir
        Tp = T_w + q_pw * p.R_plate_water_K_per_W
        u = q_pw + (Tp - T_room) / p.R_plate_room_K_per_W
        return u, Tp

    def hold_power(self, T_probe: float, T_room: float, p: Theoretical3NodeParams) -> float:
        """Heater watts holding ``T_probe`` in steady state (stirrer on)."""
        return self._steady(T_probe, T_room, p)[0]

    def initial_state(self, p, init: InitialConditions):
        if init.mode == "rest":
            return np.full(3, init.T_room)
        if init.mode == "steady":
            T = float(init.T_probe)
            _, Tp = self._steady(T, init.T_room, p)
            return np.array([Tp, T, T])
        return self.explicit_state(init)

    def linearize(self, x_op, p: Theoretical3NodeParams, T_room_op: float = 20.0):
        """Jacobian about ``x_op`` (explicit radiation and evaporation also use ``T_room_op``)."""
        _, Tw, _ = (float(v) for v in x_op)
        Cp, Cw = p.C_plate_J_per_K, p.C_water_J_per_K
        g_pw, g_pr = 1 / p.R_plate_water_K_per_W, 1 / p.R_plate_room_K_per_W
        g_wr = 1 / p.R_water_room_K_per_W
        r_w, r_r = _dq_rad(p, Tw), _dq_rad(p, T_room_op)
        e_w = p.k_evap_W_per_kPa * dp_sat_dT(Tw)
        e_r = p.k_evap_W_per_kPa * p.rh_surround * dp_sat_dT(T_room_op)
        A = np.array(
            [
                [-(g_pw + g_pr) / Cp, g_pw / Cp, 0.0],
                [g_pw / Cw, -(g_pw + g_wr + r_w + e_w) / Cw, 0.0],
                [0.0, 1 / p.tau_probe_s, -1 / p.tau_probe_s],
            ]
        )
        B = np.array(
            [
                [1 / Cp, g_pr / Cp, 0.0],
                [0.0, (g_wr + r_r + e_r) / Cw, 1 / Cw],
                [0.0, 0.0, 0.0],
            ]
        )
        C = np.array([[0.0, 0.0, 1.0]])
        D = np.zeros((1, 3))
        return A, B, C, D
