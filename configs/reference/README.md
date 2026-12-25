# Reference scenarios

Five short runs that together use every model, controller, sensor, heater, target and room. The Python and C++ engines both run them, and `tests/test_cpp_engine.py` compares the results.

They are for testing, so change them only when a block is added or its behavior is meant to change. `tests/test_reference.py` fails if a block isn't covered.

Sensor noise is off here. The same test file turns it on for scenario 2, since both engines get the same random numbers. The `scipy` solver is left out: it is a Python library, used only to check the others.
