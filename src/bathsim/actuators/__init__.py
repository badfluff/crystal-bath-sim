"""Actuators: convert a duty command (0..1) into heater watts.

Importing this package registers the built-in actuators in ``bathsim.core.registry.ACTUATORS``.
"""

from bathsim.actuators import heater  # noqa: F401  (importing registers them)
