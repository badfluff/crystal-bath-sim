"""Sensor models: quantization, noise and sample timing (no thermal lag).

Importing this package registers the built-in sensors in ``bathsim.core.registry.SENSORS``.
"""

from bathsim.sensors import ds18b20, ideal  # noqa: F401  (importing registers them)
