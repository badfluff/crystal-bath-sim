"""An example controller to copy and change. Try it with:

    uv run --extra plot bathsim run configs/scenarios/my_pi.toml

It is a plain PI controller with nothing to stop the integral from growing while the bath heats
up, so it overshoots. Fixing that is a good first exercise: compare with
``src/bathsim/controllers/firmware_pid.py``.
"""

from dataclasses import dataclass

from bathsim.core.controller import Controller
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_controller


@dataclass(frozen=True)
class MyPIParams(ParamsBase):
    Kp: float = param(0.05, unit="1/°C", min=0, max=1, doc="Duty per degree of error")
    Ki: float = param(0.00002, unit="1/(°C·s)", min=0, max=0.01, doc="Integral gain")


@register_controller("my_pi", description="Plain PI, as simple as possible")
class MyPI(Controller):
    Params = MyPIParams

    def reset(self, initial_duty=0.0):
        self.integral = initial_duty

    def update(self, ctx):
        error = ctx.setpoint - ctx.measured
        self.integral += self.p.Ki * error * ctx.dt
        return self.p.Kp * error + self.integral

    def telemetry(self):
        return {"integral": self.integral}
