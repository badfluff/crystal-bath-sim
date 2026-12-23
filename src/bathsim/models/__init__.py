"""Plant models (theoretical and data-driven).

Importing this package registers every built-in model in ``bathsim.core.registry.MODELS``.
See docs/models/model-implementation-guide.md for the specification of each model.
"""

from bathsim.models import (  # noqa: F401  (importing registers the models)
    empirical,
    theoretical,
    theoretical_1node,
)
