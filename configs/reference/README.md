# Reference scenarios

Five short runs that together use every model, controller, sensor, heater, target and room the C++ engine (Stage 3b) has to reproduce. Both engines run them, and the results are compared.

They are for testing, so change them only when a block is added or its behavior is meant to change. `tests/test_reference.py` fails if a block isn't covered.

Two things are left out on purpose:

- **Sensor noise.** It comes from NumPy's random generator, whose exact numbers a C++ engine won't reproduce. Noise needs its own statistical check.
- **The `scipy` solver.** It is a Python library, used only to check the others.
