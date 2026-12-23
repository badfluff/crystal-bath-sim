"""Data-driven models: chains of first-order lags plus a pure delay, fitted to logs.

All are written in deviation from room temperature, driven by delayed heater watts::

    inp = K · u_heater_W(t − theta)        # delay applied by the run loop
    x1' = (inp − x1) / tau1
    x2' = (x1 − x2) / tau2                 # SOPDT only
    T_probe = T_room + x_last

The states mean "degrees above room contributed by this stage". They are not physical
temperatures, so these models report only ``T_probe``.

In transfer-function form, from heater watts to probe rise above room:

* FOPDT: ``G(s) = K e^(−θs) / (τ₁s + 1)``
* SOPDT: ``G(s) = K e^(−θs) / ((τ₁s + 1)(τ₂s + 1))``

See docs/models/model-implementation-guide.md section 3 and model-B-rough-constants.md.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim.core.model import ContinuousModel, Env, InitialConditions
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_model

_FIT = "fit session_5, 2026-12-21 (model-B-rough-constants)"


class _LagChain(ContinuousModel):
    """Shared implementation for N first-order lags in series with gain K and delay θ."""

    output_names = ("T_probe",)
    env_inputs = ("T_room",)
    linear_inputs = ("u_heater_W", "T_room")

    @staticmethod
    def _taus(p) -> tuple[float, ...]:  # pragma: no cover - overridden
        raise NotImplementedError

    def input_delay_s(self, p) -> float:
        return p.theta_s

    def outputs(self, x, env: Env, p):
        return {"T_probe": env.T_room + float(x[-1])}

    def initial_state(self, p, init: InitialConditions):
        n = self.n_states()
        if init.mode == "rest":
            return np.zeros(n)
        if init.mode == "steady":
            return np.full(n, float(init.T_probe) - init.T_room)
        return self.explicit_state(init)

    def hold_power(self, T_probe: float, T_room: float, p) -> float:
        return (T_probe - T_room) / p.K_K_per_W

    def linearize(self, x_op, p):
        taus = self._taus(p)
        n = len(taus)
        A = np.zeros((n, n))
        B = np.zeros((n, 2))
        for i, tau in enumerate(taus):
            A[i, i] = -1.0 / tau
            if i > 0:
                A[i, i - 1] = 1.0 / tau
        B[0, 0] = p.K_K_per_W / taus[0]
        C = np.zeros((1, n))
        C[0, -1] = 1.0
        D = np.array([[0.0, 1.0]])  # T_probe = T_room + x_last
        return A, B, C, D


# ---- FOPDT -------------------------------------------------------------------------------


@dataclass(frozen=True)
class EmpiricalFOPDTParams(ParamsBase):
    K_K_per_W: float = param(
        1.552, unit="K/W", min=0.2, max=5, doc="Steady-state gain", source=_FIT
    )
    tau1_s: float = param(
        8205, unit="s", min=100, max=50000, doc="Time constant", log=True, source=_FIT
    )
    theta_s: float = param(120, unit="s", min=0, max=600, doc="Dead time", source=_FIT)


@register_model(
    "empirical_fopdt",
    description=(
        "First-order-plus-dead-time fit. Fits this plant poorly (RMS 0.58 °C on session 5). "
        "Use for comparison with tuning rules, not for controller design."
    ),
    default_param_set="session5_2026-12-21",
    family="data-driven",
)
class EmpiricalFOPDT(_LagChain):
    Params = EmpiricalFOPDTParams
    state_names = ("x1",)

    @staticmethod
    def _taus(p):
        return (p.tau1_s,)

    def derivatives(self, t, x, u_heater_W, env, p: EmpiricalFOPDTParams):
        return np.array([(p.K_K_per_W * u_heater_W - float(x[0])) / p.tau1_s])


# ---- SOPDT -------------------------------------------------------------------------------


@dataclass(frozen=True)
class EmpiricalSOPDTParams(ParamsBase):
    K_K_per_W: float = param(
        1.278, unit="K/W", min=0.2, max=5, doc="Steady-state gain", source=_FIT
    )
    tau1_s: float = param(
        167.3, unit="s", min=5, max=3000, doc="Fast lag (hot plate)", log=True, source=_FIT
    )
    tau2_s: float = param(
        6368, unit="s", min=500, max=50000, doc="Slow lag (water vs losses)", log=True, source=_FIT
    )
    theta_s: float = param(
        10,
        unit="s",
        min=0,
        max=600,
        doc="Dead time (probe + conversion)",
        source="grid search session_5, 2026-12-21",
    )


@register_model(
    "empirical_sopdt",
    description=(
        "Default data-driven model: two lags (plate about 3 min, water about 1.8 h) plus a "
        "short delay, fitted to logs. Ships with constants from session 5."
    ),
    default_param_set="session5_2026-12-21",
    family="data-driven",
)
class EmpiricalSOPDT(_LagChain):
    Params = EmpiricalSOPDTParams
    state_names = ("x1", "x2")

    @staticmethod
    def _taus(p):
        return (p.tau1_s, p.tau2_s)

    def derivatives(self, t, x, u_heater_W, env, p: EmpiricalSOPDTParams):
        x1, x2 = float(x[0]), float(x[1])
        return np.array([(p.K_K_per_W * u_heater_W - x1) / p.tau1_s, (x1 - x2) / p.tau2_s])
