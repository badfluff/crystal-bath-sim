"""The engine still gives the saved results of the reference runs (see ``reference_runs.py``)."""

import numpy as np
import pytest
from reference_runs import RESULTS, closed_loop_arrays, open_loop, open_loop_arrays, scenarios

from bathsim import api

pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

SCENARIOS = scenarios()

#: Different computers round the last digits differently, which can grow a little in a long run.
TOL = 1e-7


def compare(name, arrays):
    with np.load(RESULTS / f"{name}.npz") as saved:
        assert set(saved.files) == set(arrays)
        for key in saved.files:
            np.testing.assert_allclose(arrays[key], saved[key], rtol=1e-9, atol=TOL, err_msg=key)


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario(name):
    result = api.simulate(SCENARIOS[name])
    assert result.meta["engine"] == "cpp"
    compare(name, closed_loop_arrays(result))


@pytest.mark.parametrize("model", [e.name for e in api.list_models()])
def test_open_loop(model):
    compare(f"open_loop_{model}", open_loop_arrays(open_loop(model)))


def test_every_saved_result_is_checked():
    names = {*SCENARIOS, *(f"open_loop_{e.name}" for e in api.list_models())}
    assert {p.stem for p in RESULTS.glob("*.npz")} == names
