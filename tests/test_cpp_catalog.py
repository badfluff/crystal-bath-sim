"""The engine's description of itself says the same as the Python classes it will replace."""

import pytest

from bathsim import cpp_engine
from bathsim.core.params import OptionMeta
from bathsim.core.registry import ACTUATORS, MODELS, SENSORS, SOLVERS

engine = pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

KINDS = {"models": MODELS, "solvers": SOLVERS, "sensors": SENSORS, "heaters": ACTUATORS}


@pytest.mark.parametrize("kind", KINDS)
def test_same_blocks_and_parameters(kind):
    found = {block["name"]: block for block in engine.catalog()[kind]}
    registry = KINDS[kind]
    assert set(found) == set(registry.names()) - {"scipy"}
    for name, block in found.items():
        entry = registry.entry(name)
        assert block["description"] == entry.description
        params = entry.obj.Options() if kind == "solvers" else entry.obj.Params()
        want = []
        for info in params.describe():
            m, d = info.meta, {"name": info.name, "doc": info.meta.doc}
            if isinstance(m, OptionMeta):
                assert info.value == m.choices[0]
                want.append(d | {"choices": list(m.choices)})
            else:
                numbers = {"default": info.value, "min": m.min, "max": m.max}
                want.append(d | numbers | {"unit": m.unit, "log": m.log, "source": m.source})
        assert block["params"] == want


def test_models_say_more():
    for block in engine.catalog()["models"]:
        entry = MODELS.entry(block["name"])
        assert block["family"] == entry.meta["family"]
        assert block["default_param_set"] == entry.meta["default_param_set"]
        assert tuple(block["state_names"]) == entry.obj.state_names
        assert tuple(block["output_names"]) == entry.obj.output_names


def test_sensor_rules():
    cls = SENSORS.get("ds18b20")
    good, bad = cls.Params(), cls.Params(sample_period_s=0.5)
    assert engine.check_sensor("ds18b20", cpp_engine._numbers(good)) == []
    [issue] = bad.extra_validate()
    found = engine.check_sensor("ds18b20", cpp_engine._numbers(bad))
    assert found == [(issue.path, issue.message)]
