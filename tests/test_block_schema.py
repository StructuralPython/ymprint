"""Block value schemas: declaring, validating at render time, and the document JSON Schema."""
import copy
import json
import pathlib
import sys
import warnings
from importlib.metadata import EntryPoint
from typing import Literal

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph

from ymprint import Ymprint, plugins
from ymprint.errors import BlockError
from ymprint.schema import VAR_REF, for_editors


class BeamParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span: float = Field(description="Span in metres.")
    load: float = Field(description="Uniform load in kN/m.")
    support: Literal["simple", "fixed"] = Field("simple", description="End condition.")


SEEN = []


def make_app() -> Ymprint:
    app = Ymprint(name="calc", plugin_blocks=False)

    @app.block("_beam", schema=BeamParams)
    def beam_block(block_key, block_value: BeamParams, context):
        """A one-line beam summary."""
        SEEN.append(block_value)
        m = block_value.load * block_value.span**2 / 8
        return [Paragraph(f"M = {m:.1f} kNm ({block_value.support})", getSampleStyleSheet()["Normal"])]

    return app


def render(app: Ymprint, doc: dict, tmp_path: pathlib.Path):
    return app.render(copy.deepcopy(doc), tmp_path / "out.pdf", base_dir=tmp_path, discover_config=False)


# --- declaring and validating ------------------------------------------------------


def test_decorator_schema_is_stored_on_the_converter():
    app = make_app()
    assert app.blocks.get("_beam").ym_schema is BeamParams


def test_register_block_takes_a_schema():
    app = Ymprint()

    def gap(block_key, block_value, context):
        return []

    app.register_block("_gap", gap, schema=float)
    assert gap.ym_schema is float


def test_converter_gets_a_validated_model(tmp_path):
    SEEN.clear()
    render(make_app(), {"_vars": {"L": 6}, "B1": {"_beam": {"span": "$L", "load": "12.5"}}}, tmp_path)
    (value,) = SEEN
    assert isinstance(value, BeamParams)
    assert (value.span, value.load, value.support) == (6.0, 12.5, "simple")


def test_invalid_value_lists_each_problem(tmp_path):
    doc = {"B1": {"_beam_b1": {"span": "six", "support": "pinned", "colour": "red"}}}
    with pytest.raises(BlockError) as info:
        render(make_app(), doc, tmp_path)
    message = str(info.value)
    assert "'_beam_b1' has 4 problems" in message
    assert "span: Input should be a valid number" in message and "(got 'six')" in message
    assert "load: Field required" in message
    assert "support: Input should be 'simple' or 'fixed'" in message
    assert "colour: Extra inputs are not permitted" in message


def test_scalar_value_for_a_model_is_explained(tmp_path):
    with pytest.raises(BlockError, match=r"the value: Input should be a valid dictionary"):
        render(make_app(), {"B1": {"_beam": 6}}, tmp_path)



def test_a_union_reports_the_branch_that_was_meant(tmp_path):
    from typing import Optional, Union

    from pydantic import BaseModel, ConfigDict

    class Joists(BaseModel):
        model_config = ConfigDict(extra="forbid")
        spacing: str

    class Plan(BaseModel):
        model_config = ConfigDict(extra="forbid")
        joists: Union[Joists, list[Joists], None] = None
        rundown: Union[bool, Joists] = False

    app = Ymprint(plugin_blocks=False)

    @app.block("_plan", schema=Plan)
    def plan(block_key, block_value, context):
        return []

    with pytest.raises(BlockError) as info:
        render(app, {"X": {"_plan": {"joists": {"spacng": "16 in"}}}}, tmp_path)
    message = str(info.value)
    assert "'_plan' has 2 problems" in message
    assert "  - joists.spacing: Field required" in message
    assert "  - joists.spacng: Extra inputs are not permitted" in message
    assert "list[" not in message and "Joists" not in message


def test_blocks_without_a_schema_are_unchanged(tmp_path):
    seen = []
    app = Ymprint(plugin_blocks=False)

    @app.block("_raw")
    def raw(block_key, block_value, context):
        seen.append(block_value)
        return []

    render(app, {"X": {"_raw": {"anything": [1, 2]}}}, tmp_path)
    assert seen == [{"anything": [1, 2]}]


# --- plugins -------------------------------------------------------------------------

PLUGIN = '''
from pydantic import BaseModel, ConfigDict

class StampParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    size: int = 10

def stamp_block(block_key, block_value, context):
    """Stamps the page."""
    SEEN.append(block_value)
    return []

stamp_block.ym_schema = StampParams
SEEN = []

def raw_block(block_key, block_value, context):
    SEEN.append(block_value)
    return []

raw_block.raw_value = True
'''


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """install(**entries) fakes installed `ymprint.blocks` entry points."""
    (tmp_path / "schema_plugin.py").write_text(PLUGIN)
    (tmp_path / "broken_schema_plugin.py").write_text("raise ImportError('missing dependency: shapely')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "schema_plugin", raising=False)

    def install(**entries):
        eps = [EntryPoint(name, value, plugins.BLOCKS_ENTRY_POINT_GROUP) for name, value in entries.items()]
        monkeypatch.setattr(plugins, "entry_points",
                            lambda group: eps if group == plugins.BLOCKS_ENTRY_POINT_GROUP else [])
        monkeypatch.setattr(plugins, "_plugin_blocks", None)

    yield install
    plugins._plugin_blocks = None


def test_plugin_schema_attribute_validates(installed, tmp_path):
    installed(_stamp="schema_plugin:stamp_block")
    render(Ymprint(), {"R": {"_stamp": {"text": "OK", "size": "12"}}}, tmp_path)
    module = sys.modules["schema_plugin"]
    (value,) = module.SEEN
    assert isinstance(value, module.StampParams) and value.size == 12
    with pytest.raises(BlockError, match="size: Input should be a valid integer"):
        render(Ymprint(), {"R": {"_stamp": {"text": "OK", "size": "big"}}}, tmp_path)


def test_plugin_raw_value_is_honoured(installed, tmp_path):
    installed(_raw="schema_plugin:raw_block")
    render(Ymprint(), {"_vars": {"n": 3}, "R": {"_raw": "$n"}}, tmp_path)
    assert sys.modules["schema_plugin"].SEEN == ["$n"]


def test_broken_plugin_does_not_break_the_schema(installed):
    installed(_stamp="schema_plugin:stamp_block", _broken="broken_schema_plugin:anything")
    sources = {}
    from ymprint.schema import document_schema

    schema = document_schema(Ymprint(), sources)
    assert sources["_stamp"] == "declared" and sources["_broken"] == "load_failed"
    assert "missing dependency: shapely" in schema["$defs"]["block_broken"]["description"]


# --- the document schema ---------------------------------------------------------------


@pytest.fixture(scope="module")
def validator():
    return Draft202012Validator(make_app().json_schema())


def test_schema_is_valid_json_schema():
    schema = make_app().json_schema()
    Draft202012Validator.check_schema(schema)
    json.dumps(schema)
    assert schema["title"] == "calc document"


def test_declared_block_describes_its_fields():
    beam = make_app().json_schema()["$defs"]["block_beam"]
    assert beam["description"] == "A one-line beam summary."
    # The whole value may be a $var too (`_beam: $params`): if it is one, it's accepted.
    assert beam["if"] == VAR_REF and beam["then"] is True
    obj = beam["else"]
    assert obj["properties"]["span"]["description"] == "Span in metres."
    assert obj["required"] == ["span", "load"]


def test_for_editors_keeps_docs_on_the_wrapper():
    out = for_editors({"type": "number", "description": "Span.", "default": 1})
    assert out == {"description": "Span.", "default": 1, "if": VAR_REF, "then": True, "else": {"type": "number"}}
    assert for_editors({"type": "string"}) == {"type": "string"}  # free text is left alone


def test_for_editors_makes_null_a_shortcut():
    out = for_editors({"anyOf": [{"type": "number"}, {"type": "null"}], "title": "Size"})
    assert out == {"title": "Size", "if": {"anyOf": [{"type": "null"}, VAR_REF]}, "then": True,
                   "else": {"type": "number"}}


# (document, valid for the schema?, renders?)  The two disagree only where noted.
CASES = {
    "plain text": ({"Intro": ["Hello.", {"Sub": "World."}]}, True, True),
    "declared block": ({"D": {"_beam_b1": {"span": 6, "load": 12.5}}}, True, True),
    "$var and enum": ({"_vars": {"L": 6.0}, "D": {"_beam": {"span": "$L", "load": 1, "support": "fixed"}}},
                      True, True),
    "wrong type": ({"D": {"_beam": {"span": "six", "load": 1}}}, False, False),
    "bad enum": ({"D": {"_beam": {"span": 6, "load": 1, "support": "pinned"}}}, False, False),
    "unknown field": ({"D": {"_beam": {"span": 6, "load": 1, "colour": "red"}}}, False, False),
    "missing field": ({"D": {"_beam": {"span": 6}}}, False, False),
    # ymprint renders an unknown underscore key as a heading (with a warning).
    "typo'd block key": ({"D": {"_beamm": {"span": 6, "load": 1}}}, False, True),
    "scalar built-ins": ({"N": {"_info": "Careful.", "_spacer": 12, "_p": "Bare string."}}, True, True),
    "_img missing source": ({"F": {"_img": {"caption": "x"}}}, False, False),
    "_table with $var": ({"_vars": {"rows": [{"a": 1}]}, "T": {"_table": {"data": "$rows"}}}, True, True),
    "_ul list": ({"L": {"_ul": ["a", "b"]}}, True, True),
    "_ul $var": ({"_vars": {"steps": ["a", ["b"]]}, "L": {"_ul": "$steps"}}, True, True),
    "_ol $var not a list": ({"_vars": {"n": 3}, "L": {"_ol": "$n"}}, True, False),
    "_ul text": ({"L": {"_ul": "one, two"}}, False, False),
    "_doc ok": ({"_doc": {"landscape": True}, "X": "y"}, True, True),
    "_doc bad type": ({"_doc": {"landscape": "sure"}, "X": "y"}, False, False),
}


@pytest.mark.parametrize("name", CASES)
def test_schema_agrees_with_rendering(name, validator, tmp_path):
    doc, valid, renders = CASES[name]
    errors = list(validator.iter_errors(doc))
    assert (not errors) == valid, [e.message for e in errors]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            render(make_app(), doc, tmp_path)
            rendered = True
        except Exception:
            rendered = False
    assert rendered == renders


@pytest.mark.parametrize("doc, valid", [
    ({"X": [{"_include": "beam_check"}]}, True),  # shorthand: the partial's name
    ({"X": [{"_include_a": {"path": "beam_check", "with": {"span": 6}}}]}, True),
    ({"X": [{"_include": {"path": "beam_check", "bogus": 1}}]}, False),
    ({"X": [{"_include": {"with": {"span": 6}}}]}, False),
])
def test_include_forms(doc, valid, validator):
    assert validator.is_valid(doc) == valid


@pytest.mark.parametrize("frame, valid", [
    ({"left": 0, "top": 0.25, "width": 0.5, "height": 0.75, "valign": "middle"}, True),
    ({"width": 1, "height": 0.22}, True),  # left and top default to 0
    ({"left": 0, "top": 0, "width": 1}, False),  # no height
    ({"left": 0, "top": 0, "width": 1, "height": 1, "heigth": 1}, False),  # a typo
    ({"box": [0, 0, 1, 1], "width": 1, "height": 1}, False),  # both forms
    ({"left": -1, "width": 1, "height": 1}, False),
    ([0, 0, 1, 0.22], True),  # a frame may be written as its box alone
    ({"box": [0.55, 0.25, 0.45, 0.75], "valign": "middle"}, True),
    ({"box": [0, 0, 1, 1], "valign": "centre"}, False),
    ([0, 0, 1], False),
])
def test_slide_layout_frames(frame, valid, validator):
    doc = {"_doc": {"layouts": {"two-up": {"left": frame}}}, "X": "y"}
    assert validator.is_valid(doc) == valid


def test_frame_box_positions_are_labelled():
    frame = make_app().json_schema()["$defs"]["doc.FrameConfig"]
    bare = frame["anyOf"][-1]  # front matter takes no $vars, so it isn't wrapped
    titles = [item["title"] for item in bare["prefixItems"]]
    assert titles == ["left", "top", "width", "height"]


# --- the built-in blocks ----------------------------------------------------------------

from ymprint.blocks.builtin import BUILTIN_BLOCKS
from ymprint.blocks.help_texts import HELP_TEXTS
from ymprint.blocks.models import help_keys


def test_every_builtin_block_declares_its_value():
    # _help shows any value; _hc belongs to ym-handcalcs.
    undeclared = {code for code in BUILTIN_BLOCKS.codes() if getattr(BUILTIN_BLOCKS.get(code), "ym_schema", None) is None}
    assert undeclared <= {"_help", "_hc"}


def test_help_texts_do_not_repeat_a_models_keys():
    for code in BUILTIN_BLOCKS.codes():
        if help_keys(getattr(BUILTIN_BLOCKS.get(code), "ym_schema", None)) is not None:
            assert "keys" not in HELP_TEXTS.get(code, {}), code


@pytest.mark.parametrize("doc, message", [
    ({"X": {"_code": {"source": "x", "langauge": "python"}}}, "langauge: Extra inputs are not permitted"),
    ({"X": {"_hrule": {"width": 0.5}}}, "width: Extra inputs are not permitted"),
    ({"X": {"_img": {"caption": "x"}}}, "source: Field required"),
    ({"X": {"_pagebreak": [1]}}, "the value: expected a page template's name or its 0-based index"),
    ({"X": {"_spacer": "big"}}, "the value: Input should be a valid number"),
    ({"X": {"_table": {"data": [{"a": 1}], "sort": 3}}}, "sort"),
])
def test_builtin_values_are_checked(doc, message, tmp_path):
    with pytest.raises(BlockError, match=message):
        render(Ymprint(plugin_blocks=False), doc, tmp_path)


@pytest.mark.parametrize("doc", [
    {"X": {"_p": "Bare text."}},
    {"X": {"_p": {"text": "Aliased.", "style": "default"}}},
    {"X": {"_hrule": None}},
    {"X": {"_img": {"src": "missing.png"}}},  # the deprecated alias is still a source
    {"X": {"_table": {"data": [{"a": 1}], "sort": "-a", "caption": 2026}}},
    {"X": {"_dumpjson": {"path": "out.json", "vars": "a"}}},
    {"X": {"_pagebreak": None, "_nextpagetemplate": 0}},
])
def test_builtin_short_forms_are_valid(doc):
    assert Draft202012Validator(Ymprint(plugin_blocks=False).json_schema()).is_valid(doc)


def test_plugin_model_keys_show_in_help(installed):
    installed(_stamp="schema_plugin:stamp_block")
    from ymprint.blocks.help_block import block_help

    items = block_help("_stamp", Ymprint().render_blocks())["items"]
    assert ("pre", "Stamps the page.") in items
    assert ("key", "text", "Required.") in items and ("key", "size", "Default 10.") in items



# --- error messages an editor shows ----------------------------------------------------------

from jsonschema.exceptions import best_match


@pytest.mark.parametrize("app, doc, message", [
    ("calc", {"D": {"_beam": {"span": "six", "load": 1}}}, "'six' is not of type 'number'"),
    ("calc", {"D": [{"_beam": {"span": 6, "load": 1, "support": "pinned"}}]}, "'pinned' is not one of ['simple', 'fixed']"),
    ("calc", {"D": {"_beam": {"span": 6}}}, "'load' is a required property"),
    ("ym", {"X": {"_code": {"source": "x", "size": "big"}}}, "'big' is not of type 'number'"),
    ("ym", {"X": {"_hrule": {"cap": "flat"}}}, "'flat' is not one of ['square', 'round', 'butt']"),
    ("ym", {"X": {"_p": {"style": "fine"}}}, "'content' is a required property"),
    ("ym", {"X": {"_p": ["a"]}}, "['a'] is not of type 'string', 'number'"),
    ("ym", {"X": [{"_include": {"path": "p", "bogus": 1}}]}, "('bogus' was unexpected)"),
    ("ym", {"X": {"_tabel": {}}}, "'_tabel' does not match"),
])
def test_one_clear_error(app, doc, message):
    schema = make_app().json_schema() if app == "calc" else Ymprint(plugin_blocks=False).json_schema()
    errors = list(Draft202012Validator(schema).iter_errors(doc))
    assert len(errors) == 1, [e.message for e in errors]
    assert message in best_match(iter(errors)).message


def test_unknown_key_message_for_editors():
    then = Ymprint(plugin_blocks=False).json_schema()["propertyNames"]["then"]
    assert then["patternErrorMessage"].startswith("Not a block or document key")
    assert "_table" in then["patternErrorMessage"]
