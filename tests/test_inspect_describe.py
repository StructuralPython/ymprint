"""The variable inspector's describe(): any value, never an exception."""
from pydantic import BaseModel

from ymprint.inspect_vars import describe


class Joist(BaseModel):
    span: float = 12.0
    spacing: float = 1.333


def test_a_pydantic_model_shows_its_fields():
    d = describe("j", Joist())
    assert [c["name"] for c in d["children"]] == ["span", "spacing"]


def test_a_pydantic_model_class_is_described_without_failing():
    d = describe("Joist", Joist)
    assert d["name"] == "Joist" and "children" not in d


def test_an_object_whose_children_fail_is_shown_without_them():
    class Odd:
        model_fields = property(lambda self: (_ for _ in ()).throw(RuntimeError("no")))
    d = describe("odd", Odd())
    assert d["type"] == "Odd" and "children" not in d
