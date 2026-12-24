"""Setpoint profiles.

Importing this package registers them in ``bathsim.core.registry.SETPOINTS``. Stage 3 adds
chained recipes and room-temperature profiles.
"""

from bathsim.profiles import setpoints  # noqa: F401  (importing registers them)
