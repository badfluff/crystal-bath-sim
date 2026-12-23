import math
from dataclasses import FrozenInstanceError, dataclass

import pytest

from bathsim.core.issues import ValidationError
from bathsim.core.params import OptionMeta, ParamMeta, ParamsBase, option, param


@dataclass(frozen=True)
class DemoParams(ParamsBase):
    C_water_J_per_K: float = param(4400, unit="J/K", min=500, max=20000, doc="Heat capacity")
    R_loss_K_per_W: float = param(1.28, unit="K/W", min=0.1, max=10, doc="Loss", log=True)
    theta_s: float = param(10, unit="s", min=0, max=600, doc="Dead time", source="fit")
    gain_K_per_W: float = param(1.0, unit="K/W", min=-5, max=5, doc="May be negative")
    radiation: str = option("lumped", choices=("lumped", "explicit"), doc="Radiation model")

    @property
    def tau_s(self) -> float:
        return self.C_water_J_per_K * self.R_loss_K_per_W


def test_defaults_are_valid():
    p = DemoParams()
    assert p.validate() == []
    assert p.checked() is p
    assert math.isclose(p.tau_s, 4400 * 1.28)


def test_frozen():
    with pytest.raises(FrozenInstanceError):
        DemoParams().theta_s = 3  # type: ignore[misc]


def test_describe_carries_metadata():
    info = {i.name: i for i in DemoParams().describe()}
    assert list(info) == [
        "C_water_J_per_K",
        "R_loss_K_per_W",
        "theta_s",
        "gain_K_per_W",
        "radiation",
    ]
    m = info["R_loss_K_per_W"].meta
    assert isinstance(m, ParamMeta) and m.unit == "K/W" and m.log and m.min == 0.1
    assert info["theta_s"].meta.source == "fit"
    assert info["radiation"].kind == "option"
    assert isinstance(info["radiation"].meta, OptionMeta)
    assert "tau_s" not in info  # derived properties are not fields


def test_out_of_range_flagged():
    p = DemoParams(C_water_J_per_K=100.0)
    (issue,) = p.validate()
    assert issue.path == "C_water_J_per_K" and issue.severity == "error"
    with pytest.raises(ValidationError):
        p.checked()


@pytest.mark.parametrize("name", ["C_water_J_per_K", "R_loss_K_per_W"])
def test_non_positive_R_and_C_flagged(name):
    issues = DemoParams(**{name: 0.0}).validate()
    assert any("must be > 0" in i.message for i in issues)


def test_negative_allowed_when_range_allows():
    assert DemoParams(gain_K_per_W=-1.0).validate() == []


def test_theta_limit():
    issues = DemoParams(theta_s=700.0).validate()
    assert any("600" in i.message for i in issues)


def test_non_finite_flagged():
    assert DemoParams(gain_K_per_W=float("nan")).validate()[0].message.startswith("must be finite")


def test_bad_option_flagged():
    assert DemoParams(radiation="bogus").validate()[0].path == "radiation"


def test_replace_validates_and_coerces():
    p = DemoParams().replace(theta_s=20)
    assert p.theta_s == 20.0 and isinstance(p.theta_s, float)
    with pytest.raises(ValidationError):
        DemoParams().replace(theta_s=-1)
    assert DemoParams().replace(theta_s=-1, validate=False).theta_s == -1.0
    with pytest.raises(ValidationError, match="unknown parameter"):
        DemoParams().replace(nope=1)
    with pytest.raises(ValidationError, match="must be a number"):
        DemoParams().replace(theta_s=True)


def test_dict_round_trip():
    p = DemoParams().replace(theta_s=12.5, radiation="explicit")
    assert DemoParams.from_dict(p.to_dict()) == p


def test_from_dict_unknown_key():
    with pytest.raises(ValidationError, match="unknown parameter"):
        DemoParams.from_dict({"theta_s": 1, "typo_s": 2})


def test_from_dict_missing_keys_use_defaults():
    assert DemoParams.from_dict({"theta_s": 5}).C_water_J_per_K == 4400.0


def test_param_declaration_checks():
    with pytest.raises(ValueError):
        param(1, unit="", min=2, max=1, doc="")
    with pytest.raises(ValueError):
        param(1, unit="", min=0, max=1, doc="", log=True)
    with pytest.raises(ValueError):
        option("x", choices=("a",), doc="")
