"""Setpoint and room-temperature profiles.

Importing this package registers them in ``SETPOINTS`` and ``ROOMS`` in
``bathsim.core.registry``.
"""

from bathsim.profiles import recipe, rooms, setpoints  # noqa: F401  (importing registers them)
