"""``theoretical_1node``: the simplest possible bath.

All heat capacity sits in the water, heater power goes straight into it, and one thermal
resistance connects it to the room. The probe reads the water exactly. It isn't realistic
(no plate or probe lag), but it has a closed-form solution, so it is the reference model
for the solver tests::

    C · dT/dt = u − (T − T_room) / R
    T(t) = T_room + u·R + (T0 − T_room − u·R) · exp(−t / (R·C))      (constant u)

See docs/models/model-implementation-guide.md section 2.3.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim.core.model import ContinuousModel, Env, InitialConditions
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_model

_SOURCE = "model guide 2.3 (teaching defaults, close to the session 5 fit)"


@dataclass(frozen=True)
class Theoretical1NodeParams(ParamsBase):
    C_water_J_per_K: float = param(
        4400, unit="J/K", min=500, max=20000, doc="Heat capacity of water + beaker", source=_SOURCE
    )
    R_water_room_K_per_W: float = param(
        1.28, unit="K/W", min=0.1, max=10, doc="Water -> room thermal resistance", source=_SOURCE
    )

    @property
    def tau_s(self) -> float:
        """Time constant R·C in seconds."""
        return self.C_water_J_per_K * self.R_water_room_K_per_W


@register_model(
    "theoretical_1node",
    description=(
        "Teaching and test baseline: one heat capacity, one loss resistance, heater straight "
        "into the water. Has a closed-form solution."
    ),
    default_param_set="default",
    family="physics",
)
class Theoretical1Node(ContinuousModel):
    Params = Theoretical1NodeParams
    state_names = ("T_water",)
    output_names = ("T_probe", "T_water", "P_loss_W")
    env_inputs = ("T_room",)
    linear_inputs = ("u_heater_W", "T_room")

    def derivatives(self, t, x, u_heater_W, env: Env, p: Theoretical1NodeParams):
        T = float(x[0])
        loss = (T - env.T_room) / p.R_water_room_K_per_W
        return np.array([(u_heater_W - loss) / p.C_water_J_per_K])

    def outputs(self, x, env: Env, p: Theoretical1NodeParams):
        T = float(x[0])
        return {
            "T_probe": T,
            "T_water": T,
            "P_loss_W": (T - env.T_room) / p.R_water_room_K_per_W,
        }

    def initial_state(self, p, init: InitialConditions):
        if init.mode == "rest":
            return np.array([init.T_room])
        if init.mode == "steady":
            return np.array([float(init.T_probe)])
        return self.explicit_state(init)

    def hold_power(self, T_probe: float, T_room: float, p: Theoretical1NodeParams) -> float:
        return (T_probe - T_room) / p.R_water_room_K_per_W

    def linearize(self, x_op, p: Theoretical1NodeParams):
        C, R = p.C_water_J_per_K, p.R_water_room_K_per_W
        A = np.array([[-1.0 / (R * C)]])
        B = np.array([[1.0 / C, 1.0 / (R * C)]])
        Cm = np.array([[1.0]])
        D = np.zeros((1, 2))
        return A, B, Cm, D


def exact_response(
    t: float | np.ndarray, T0: float, u_W: float, T_room: float, p: Theoretical1NodeParams
) -> float | np.ndarray:
    """Closed-form water temperature at time ``t`` for constant heater power ``u_W``."""
    T_inf = T_room + u_W * p.R_water_room_K_per_W
    decay = np.exp(-np.asarray(t, dtype=float) / p.tau_s)
    out = T_inf + (T0 - T_inf) * decay
    return float(out) if np.ndim(out) == 0 else out


__all__ = ["Theoretical1Node", "Theoretical1NodeParams", "exact_response"]
