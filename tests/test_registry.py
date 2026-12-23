import pytest

from bathsim.core.registry import Registry, UnknownNameError


def test_register_get_list():
    reg: Registry[object] = Registry("widget")

    @reg.decorator("b_thing", description="B", color="red")
    class B:
        pass

    reg.register("a_thing", 42, description="A")
    assert reg.get("b_thing") is B
    assert reg.names() == ["a_thing", "b_thing"]
    assert [e.description for e in reg.list()] == ["A", "B"]
    assert reg.entry("b_thing").meta["color"] == "red"
    assert "a_thing" in reg and len(reg) == 2


def test_duplicate_rejected():
    reg: Registry[int] = Registry("widget")
    reg.register("x", 1, description="x")
    with pytest.raises(ValueError, match="already registered"):
        reg.register("x", 2, description="x")


def test_unknown_lists_available():
    reg: Registry[int] = Registry("widget")
    reg.register("alpha", 1, description="a")
    with pytest.raises(UnknownNameError, match="Available: alpha"):
        reg.get("beta")


@pytest.mark.parametrize("bad", ["", "Has Caps", "with-dash", "space name"])
def test_name_rules(bad):
    with pytest.raises(ValueError):
        Registry("widget").register(bad, 1, description="d")


def test_description_required():
    with pytest.raises(ValueError):
        Registry("widget").register("x", 1, description="")


def test_unregister():
    reg: Registry[int] = Registry("widget")
    reg.register("x", 1, description="x")
    reg.unregister("x")
    assert "x" not in reg
