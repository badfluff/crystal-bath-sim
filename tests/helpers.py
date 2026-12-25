"""Things that several tests share."""

import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from bathsim.controllers.loader import load_controller_file

ROOT = Path(__file__).resolve().parents[1]

#: For tests of what only g++ does.
needs_gcc = pytest.mark.skipif(sys.platform == "win32", reason="needs g++")

LEVEL = """
#include <bathsim/controller.hpp>
class Level {{
public:
    static constexpr bathsim::ParamInfo params[] = {{{{"{param}", {value}, 0, 1, "", "duty"}}}};
    explicit Level(const double* p) : level(p[0]) {{}}
    void reset(double) {{}}
    double update(const bathsim::Context&) {{ return level{extra}; }}
private:
    double level;
}};
BATHSIM_CONTROLLER(Level, "{name}", "test")
"""


def write_level(path, name="level", param="level", value=0.25, extra=""):
    """A controller file that always gives the same duty: ``value``, changed by ``extra``."""
    path.write_text(LEVEL.format(name=name, param=param, value=value, extra=extra), "utf-8")
    return path


def own_controller(name):
    """A controller from ``tests/controllers/``."""
    return load_controller_file(Path(__file__).parent / "controllers" / f"{name}.cpp")


def exact_1node(t, T0, u_W, T_room, p):
    """Exact solution of ``theoretical_1node`` for constant power and room temperature."""
    final = T_room + u_W * p.R_water_room_K_per_W
    return final + (T0 - final) * np.exp(-t / (p.R_water_room_K_per_W * p.C_water_J_per_K))


def scipy_states(model, x0, pieces, t_end, env, rtol=1e-10, atol=1e-10):
    """The state at ``t_end`` from SciPy: an independent solver on the engine's equations.

    ``pieces`` is a list of ``(start time, heater watts)`` as the bath sees them, after any delay.
    """
    x = np.asarray(x0, float)
    ends = [t for t, _ in pieces[1:]] + [t_end]
    for (t0, u_W), t1 in zip(pieces, ends, strict=True):

        def f(_t, y, u_W=u_W):
            return model.derivatives(y, u_W, env)

        x = solve_ivp(f, (t0, t1), x, method="LSODA", rtol=rtol, atol=atol).y[:, -1]
    return x


__all__ = ["ROOT", "exact_1node", "needs_gcc", "scipy_states", "own_controller", "write_level"]
