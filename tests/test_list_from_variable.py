"""`_ul: $var` / `_ol: $var`: a list (or nested list) computed in Python."""
import pathlib

import pytest
from reportlab.platypus import ListFlowable

from ymprint.config.config_loaders import load_report_config
from ymprint.config.font_registry import register_fonts
from ymprint.content_converters import ShownText, computed_list_items
from ymprint.context_builder import build_context
from ymprint.exceptions import YMPrintSyntaxException
from ymprint.story_builder import build_story


@pytest.fixture
def ctx():
    register_fonts()  # the bullets' fallback font
    styles, tablestyles, doctemplate = load_report_config()
    return build_context(
        {}, styles, doctemplate, tablestyles, {},
        pathlib.Path.cwd(), pathlib.Path.cwd(), pathlib.Path.cwd(),
    )


def lists(story):
    return [f for f in story if isinstance(f, ListFlowable)]


def texts(listflowable):
    """The items' text, a nested list as a python list."""
    out = []
    for item in listflowable._flowables:
        out.append(texts(item) if isinstance(item, ListFlowable) else item.getPlainText())
    return out


# --- computed_list_items ---------------------------------------------------------

def test_items_are_shown_text():
    items = computed_list_items(["a", 2, 0.5, None])
    assert items == ["a", "2", "0.5", ""]
    assert all(isinstance(i, ShownText) for i in items)


def test_nested_sequences_are_sub_lists():
    assert computed_list_items(["a", ("b", ["c"]), "d"]) == ["a", ["b", ["c"]], "d"]


def test_mapping_is_items_with_their_sub_lists():
    assert computed_list_items({"Gravity": ["Dead", "Live"], "Lateral": "Wind", "Other": None}) == [
        "Gravity", ["Dead", "Live"], "Lateral", ["Wind"], "Other",
    ]
    assert computed_list_items(["x", {"y": ["z"]}]) == ["x", "y", ["z"]]


def test_any_iterable_is_a_list():
    assert computed_list_items(range(3)) == ["0", "1", "2"]
    assert computed_list_items(f"#{n}" for n in (1, 2)) == ["#1", "#2"]


def test_empty_sub_lists_are_dropped():
    assert computed_list_items(["a", [], "b"]) == ["a", "b"]


@pytest.mark.parametrize("value", ["text", 3, 1.5, None, b"bytes"])
def test_a_value_that_is_not_a_list_raises(value):
    with pytest.raises(TypeError):
        computed_list_items(value)


# --- in a document -----------------------------------------------------------------

def test_ul_from_a_variable(ctx):
    ctx["vars"]["members"] = ["W310x39 beam", "HSS column"]
    (ul,) = lists(build_story({"Members": {"_ul": "$members"}}, ctx))
    assert texts(ul) == ["W310x39 beam", "HSS column"]


def test_nested_list_from_a_variable(ctx):
    ctx["vars"]["loads"] = ["Gravity", ["Dead 1.2 kPa", "Live 2.4 kPa"], "Lateral", ["Wind"]]
    (ul,) = lists(build_story({"_ul": "$loads"}, ctx))
    assert texts(ul) == ["Gravity", ["Dead 1.2 kPa", "Live 2.4 kPa"], "Lateral", ["Wind"]]


def test_ol_from_a_variable_numbers_each_level(ctx):
    ctx["vars"]["steps"] = ["one", ["a", "b"], "two"]
    (ol,) = lists(build_story({"_ol": "$steps"}, ctx))
    assert texts(ol) == ["one", ["a", "b"], "two"]
    nested = ol._flowables[1]
    assert [p.bulletText[0].text for p in nested._flowables] == ["1. ", "2. "]
    assert [p.bulletText[0].text for p in (ol._flowables[0], ol._flowables[2])] == ["1. ", "2. "]


def test_list_item_form_and_suffix(ctx):
    ctx["vars"]["xs"] = ["x"]
    story = build_story({"S": ["intro", {"_ul_a": "$xs"}, {"_ol_b": "$xs"}]}, ctx)
    assert len(lists(story)) == 2


def test_path_into_a_variable(ctx):
    ctx["vars"]["beam"] = {"notes": ["Braced at thirds"]}
    (ul,) = lists(build_story({"_ul": "$beam.notes"}, ctx))
    assert texts(ul) == ["Braced at thirds"]


def test_computed_items_are_text_not_markup(ctx):
    # Shown as they are, as a data table's cells are: no markup, Markdown or Jinja.
    ctx["vars"]["risky"] = ["a < b & c", "x**2", "{{ nope }}", "<b>bold</b>"]
    (ul,) = lists(build_story({"_ul": "$risky"}, ctx))
    assert texts(ul) == ["a < b & c", "x**2", "{{ nope }}", "<b>bold</b>"]


def test_empty_computed_list_renders_nothing_but_builds(ctx):
    ctx["vars"]["none"] = []
    build_story({"H": {"_ul": "$none"}}, ctx)


def test_written_lists_still_template(ctx):
    ctx["vars"]["span"] = 6
    (ul,) = lists(build_story({"_ul": ["span {{ span }} m", "**bold**"]}, ctx))
    assert texts(ul)[0] == "span 6 m"


def test_empty_ul_is_no_items(ctx):
    assert lists(build_story({"H": {"_ul": None}}, ctx))[0]._flowables == []


def test_undefined_variable(ctx):
    with pytest.raises(YMPrintSyntaxException, match="no variable 'missing'"):
        build_story({"_ul": "$missing"}, ctx)


def test_variable_that_is_not_a_list(ctx):
    ctx["vars"]["n"] = 3
    with pytest.raises(YMPrintSyntaxException, match=r"\$n is a int, not a list"):
        build_story({"_ol": "$n"}, ctx)


def test_text_variable_suggests_braces(ctx):
    ctx["vars"]["s"] = "one"
    with pytest.raises(YMPrintSyntaxException, match=r"\{\{s\}\}"):
        build_story({"_ul": "$s"}, ctx)


def test_plain_text_is_an_error_not_a_bullet_per_character(ctx):
    with pytest.raises(YMPrintSyntaxException, match="takes a list of items"):
        build_story({"_ul": "one, two"}, ctx)


def test_from_a_py_block(tmp_path):
    import pymupdf
    from ymprint.app import Ymprint

    doc = {
        "Members": [
            {"_py": {"source": "sizes = [f'W310x{m}' for m in (39, 45)]\nnotes = {'Checked': ['Bending', 'Shear']}", "echo": False}},
            {"_ul": "$sizes"},
            {"_ol": "$notes"},
        ],
    }
    out = tmp_path / "out.pdf"
    Ymprint(plugin_blocks=False).render(doc, out, base_dir=tmp_path, discover_config=False)
    text = pymupdf.open(out)[0].get_text()
    for expected in ("W310x39", "W310x45", "1. Checked", "1. Bending", "2. Shear"):
        assert expected in text
