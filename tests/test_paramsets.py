from dataclasses import dataclass

import pytest

from bathsim.core.issues import ValidationError
from bathsim.core.params import ParamsBase, param
from bathsim.core.paramsets import (
    ParamSet,
    default_param_set,
    find_param_set,
    list_param_sets,
    load_param_set,
    save_param_set,
)
from bathsim.core.registry import MODELS


@dataclass(frozen=True)
class ToyParams(ParamsBase):
    K_K_per_W: float = param(1.0, unit="K/W", min=0.1, max=5, doc="gain")
    tau1_s: float = param(100, unit="s", min=1, max=1000, doc="lag")


class ToyModel:
    Params = ToyParams


@pytest.fixture
def toy_registered():
    MODELS.register("toy_model", ToyModel, description="test only")
    yield
    MODELS.unregister("toy_model")


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_round_trip(tmp_path):
    ps = ParamSet("toy_model", "fit_a", ToyParams(K_K_per_W=2.5), {"source": "unit test"})
    path = save_param_set(ps, directory=tmp_path)
    assert path.name == "toy_model__fit_a.toml"
    back = load_param_set(path, ToyParams)
    assert back.params == ps.params
    assert back.meta["source"] == "unit test"
    assert back.from_file == {"K_K_per_W", "tau1_s"}  # save writes every parameter


def test_registry_lookup_and_defaults(tmp_path, toy_registered):
    p = write(
        tmp_path / "toy_model__x.toml",
        '[meta]\nmodel = "toy_model"\nset = "x"\ncreated = 2026-12-21\n[params]\ntau1_s = 50\n',
    )
    ps = load_param_set(p)
    assert ps.params == ToyParams(tau1_s=50.0)
    assert ps.from_file == {"tau1_s"}
    assert ps.label == "toy_model__x"


def test_unknown_key_rejected(tmp_path):
    p = write(
        tmp_path / "toy_model__x.toml",
        '[meta]\nmodel = "toy_model"\nset = "x"\n[params]\ntau_typo_s = 50\n',
    )
    with pytest.raises(ValidationError, match="unknown parameter"):
        load_param_set(p, ToyParams)


def test_invalid_value_rejected(tmp_path):
    p = write(
        tmp_path / "toy_model__x.toml",
        '[meta]\nmodel = "toy_model"\nset = "x"\n[params]\ntau1_s = 5000\n',
    )
    with pytest.raises(ValidationError, match="outside"):
        load_param_set(p, ToyParams)


def test_filename_must_match_meta(tmp_path):
    p = write(tmp_path / "toy_model__y.toml", '[meta]\nmodel = "toy_model"\nset = "x"\n')
    with pytest.raises(ValidationError, match="should be"):
        load_param_set(p, ToyParams)


def test_meta_required(tmp_path):
    p = write(tmp_path / "toy_model__x.toml", "[params]\ntau1_s = 5\n")
    with pytest.raises(ValidationError, match=r"meta\.model"):
        load_param_set(p, ToyParams)


def test_list_find_default(tmp_path, toy_registered):
    for name in ("b", "a"):
        save_param_set(ParamSet("toy_model", name, ToyParams()), directory=tmp_path)
    assert [p.stem for p in list_param_sets("toy_model", [tmp_path])] == [
        "toy_model__a",
        "toy_model__b",
    ]
    assert find_param_set("toy_model", "b", [tmp_path]).name == "b"
    with pytest.raises(FileNotFoundError):
        find_param_set("toy_model", "zzz", [tmp_path])
    d = default_param_set("toy_model", [tmp_path])
    assert d.name == "defaults" and d.params == ToyParams()
