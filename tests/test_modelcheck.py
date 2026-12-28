"""The same scenario on several models."""

import pytest

from bathsim import api

SHORT = {
    "controller": {"name": "firmware_pid"},
    "setpoint": {"kind": "constant", "T_C": 40},
    "model": {"name": "empirical_sopdt", "params": {"K_K_per_W": 1.1}},
    "initial": {"T_room": 21},
    "sim": {"t_end_s": 1800, "record_dt_s": 10},
}


def test_every_model_gives_what_simulate_gives():
    scn = api.Scenario.from_dict(SHORT)
    seen = []
    results = api.check_models(scn, on_done=lambda name, r: seen.append(name))
    assert list(results) == [e.name for e in api.list_models()] == sorted(seen)
    for name, result in results.items():
        alone = api.simulate(api.on_model(scn, name))
        assert (result["T_probe"] == alone["T_probe"]).all()
    assert results["empirical_sopdt"].scenario == scn  # with its changed value


def test_explicit_states_are_only_for_their_own_model():
    scn = api.Scenario.from_dict(SHORT).with_value(
        "initial",
        {"mode": "explicit", "T_room": 21, "states": {"nope": 1}, "u_before_start_W": 0},
    )
    results = api.check_models(scn, ["theoretical_1node", "empirical_sopdt"])
    assert results["theoretical_1node"]["T_probe"][0] == pytest.approx(21, abs=0.2)
    assert isinstance(results["empirical_sopdt"], api.ValidationError)  # and the other still ran


def test_it_can_be_cancelled():
    with pytest.raises(api.SimulationCancelled):
        api.check_models(api.Scenario.from_dict(SHORT), cancel=lambda: True)
