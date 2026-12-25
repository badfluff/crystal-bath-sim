# Reference scenarios

Five short runs that together use every model, controller, sensor, heater, target and room. `tests/test_reference_results.py` compares them with saved results from the original Python engine.

They are for testing, so change them only when a block is added or its behavior is meant to change. Then make the saved results again with `uv run python tests/reference_runs.py`. `tests/test_reference.py` fails if a block isn't covered.
