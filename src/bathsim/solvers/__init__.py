"""ODE solvers that advance a ContinuousModel with input held constant over a segment.

Importing this package registers the built-in solvers in ``bathsim.core.registry.SOLVERS``.
"""

from bathsim.solvers import fixed_step, scipy_ivp  # noqa: F401  (registers the solvers)
