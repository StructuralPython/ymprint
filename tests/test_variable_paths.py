"""`$var` paths: `$beam.span`, `$loads[0]`, looked up as Jinja does."""
import pytest
from jinja2 import Environment

from ymprint import Ymprint
from ymprint.blocks import convert_blocks, retrieve_block_variables
from ymprint.errors import BlockError
from ymprint.variables import VariableError, is_reference, parse, resolve


class Beam:
    span = 6.0
    _private = 1

    def __init__(self):
        self.supports = [{"kind": "pin"}, {"kind": "roller"}]


VARS = {"beam": Beam(), "d": {"a": {"x": 1}, "items": 5, "two words": 2}, "loads": [10, 20, 30]}


@pytest.mark.parametrize("text, template", [
    ("$beam.span", "beam.span"),
    ("$beam._private", "beam._private"),
    ("$beam.supports[-1].kind", "beam.supports[-1].kind"),
    ('$beam.supports.0["kind"]', 'beam.supports.0["kind"]'),
    ("$d.a.x", "d.a.x"),
    ("$d['items']", "d['items']"),
    ("$d['two words']", "d['two words']"),
    ("$loads.1", "loads.1"),
    ("$loads[ 2 ]", "loads[ 2 ]"),
])
def test_a_path_finds_what_jinja_finds(text, template):
    expected = Environment().compile_expression(template)(**VARS)
    assert resolve(text, VARS) == expected


def test_a_dot_prefers_the_attribute_as_jinja_does():
    # `{{ d.items }}` is the dict's method in Jinja too; brackets reach the key.
    assert resolve("$d.items", VARS) == VARS["d"].items
    assert resolve("$d['items']", VARS) == 5


@pytest.mark.parametrize("text", ["$beam", "$$beam", "$beam.span", "$a.b[0]['c'].d", "$x.0"])
def test_references(text):
    assert is_reference(text)


@pytest.mark.parametrize("text", ["$", "$1x", "$beam.", "$beam[", "$beam[x]", "beam.span", "$beam span", "cost: $5"])
def test_not_references(text):
    assert not is_reference(text)


def test_parse():
    ref = parse("$beam.supports[-1]['kind'].x.0")
    assert ref.name == "beam"
    assert ref.steps == (("attr", "supports"), ("item", -1), ("item", "kind"), ("attr", "x"), ("item", 0))


@pytest.mark.parametrize("text, message", [
    ("$d.a.y", "$d.a has no key 'y'. Its keys: 'x'."),
    ("$loads[5]", "$loads has no item 5: it has 3."),
    ("$beam.depth", "$beam (a Beam) has no attribute or key 'depth'."),
    ("$beam.supports[0].size", "$beam.supports[0] has no key 'size'. Its keys: 'kind'."),
])
def test_a_path_that_leads_nowhere_says_where_it_stopped(text, message):
    with pytest.raises(VariableError) as info:
        resolve(text, VARS)
    assert str(info.value) == message


def test_an_undefined_variable_is_a_key_error():
    with pytest.raises(KeyError):
        resolve("$nope.x", VARS)


def test_block_values_follow_paths():
    context = {"vars": VARS}
    value = {"a": "$beam.span", "b": ["$loads[0]", "$d.a"], "c": "$undefined.x", "d": "plain"}
    assert retrieve_block_variables(value, context) == {"a": 6.0, "b": [10, {"x": 1}], "c": "$undefined.x", "d": "plain"}


def test_a_broken_path_in_a_block_names_the_block():
    app = Ymprint(plugin_blocks=False)
    context = {"vars": dict(VARS), "blocks": app.blocks}
    with pytest.raises(BlockError, match=r"Block '_spacer': \$d.a has no key 'height'"):
        convert_blocks("_spacer", "$d.a.height", context)


def test_a_document_uses_paths(tmp_path):
    doc = tmp_path / "doc.yml"
    doc.write_text(
        "_vars:\n"
        "  sizes: {gap: 12}\n"
        "  rows: {main: [{a: 1, b: 2}]}\n"
        "Report:\n"
        "  - _spacer: $sizes.gap\n"
        "  - $rows.main\n"
        "  - _table:\n"
        "      data: $rows['main']\n"  # in block style; a flow mapping needs it quoted
        "  - _table: {data: \"$rows['main']\"}\n"
    )
    Ymprint(plugin_blocks=False).render(doc, mode="convert")
    assert doc.with_suffix(".pdf").exists()
