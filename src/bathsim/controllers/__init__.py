"""Controllers: the built-in ones, and compiling and loading your own.

Importing this package registers the built-in controllers in
``bathsim.core.registry.CONTROLLERS``. They are compiled together with the engine.
"""

from bathsim import engine
from bathsim.core.controller import controller_class
from bathsim.core.registry import CONTROLLERS

for _path in sorted(engine.CONTROLLER_DIR.glob(f"*{engine.LIBRARY_SUFFIX}")):
    _cls = controller_class(engine.ControllerLibrary(str(_path)))
    CONTROLLERS.register(_cls.name, _cls, description=_cls.library.doc, builtin=True)
