"""Built-in controllers.

Importing this package registers them in ``bathsim.core.registry.CONTROLLERS``.
"""

from bathsim.controllers import basic, firmware_pid  # noqa: F401  (importing registers them)
