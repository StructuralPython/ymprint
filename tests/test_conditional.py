"""`_conditional`: content shown only when a condition holds (ymprint.conditionals)."""
import pathlib
import textwrap
from importlib.util import find_spec

import pymupdf
import pytest

from ymprint import Ymprint
from ymprint.blocks.registry import BlockRegistry
from ymprint.conditionals import condition_names, evaluate_condition, extract_conditional
from ymprint.errors import BlockError

needs_units = pytest.mark.skipif(find_spec("forallpeople") is None, reason="forallpeople is not installed")


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


def render(root: pathlib.Path, document: str):
    source = write(root / "doc.yml", document)
    Ymprint().render(source, root / "doc.pdf")
    with pymupdf.open(root / "doc.pdf") as pdf:
        return " ".join("".join(page.get_text() for page in pdf).split()), pdf.get_toc()


def holds(condition, **variables) -> bool:
    return evaluate_condition("_conditional", condition, variables)


# --- syntax ------------------------------------------------------------------------

def test_extract_conditional_forms():
    value = {"condition": "x", "content": "y"}
    assert extract_conditional("_conditional", value) == ("_conditional", value)
    assert extract_conditional("_conditional_deflection", value) == ("_conditional_deflection", value)
    assert extract_conditional(None, {"_conditional": value}) == ("_conditional", value)
    assert extract_conditional("_conditionals", value) is None
    assert extract_conditional("Heading", value) is None


def test_conditional_is_reserved():
    with pytest.raises(ValueError, match="reserved"):
        BlockRegistry().register("_conditional", lambda k, v, c: [])


# --- the condition -----------------------------------------------------------------

@pytest.mark.parametrize("condition, expected", [
    ("span > 6", True),
    ("span > 6 and kind == 'beam'", True),
    ("span > 10 or kind != 'beam'", False),
    ("not checked", True),
    ("kind in ['beam', 'girder']", True),
    ("kind not in ('joist',)", True),
    ("3 < span <= 8", True),
    ("note is None", True),
    ("span / depth > 20", True),
    ("span ** 2 - 1 > 48", True),
    ("-span < 0", True),
    ("loads['floor']['D'] == 15", True),
    ("loads.floor.D == 15", True),  # a mapping's keys as attributes, as in {{ }}
    ("members[0] == 'J1'", True),
    ("members[-1:] == ['FB1']", True),
    ("members", True),  # truthiness of a non-empty list
    ("'10 in' == label", True),  # a unit-looking string stays a string
    (True, True),
    (False, False),
])
def test_conditions(condition, expected):
    variables = dict(span=7.5, depth=0.3, kind="beam", checked=False, note=None,
                     loads={"floor": {"D": 15}}, members=["J1", "FB1"], label="10 in")
    assert holds(condition, **variables) is expected


def test_and_or_short_circuit():
    # `missing` is never looked up: the left side decides.
    assert holds("False and missing") is False
    assert holds("True or missing") is True


@pytest.mark.parametrize("condition, message", [
    ("len(members) > 2", "function calls aren't allowed in a condition: len\\(members\\)"),
    ("kind.upper() == 'BEAM'", "function calls aren't allowed"),
    ("__import__", "names that start with `__`"),
    ("kind.__class__", "attributes that start with `_`"),
    ("[m for m in members]", "comprehensions aren't allowed"),
    ("(x := 3) > 2", "`:=` aren't allowed"),
    ("a if b else c", "`x if c else y` aren't allowed"),
    ("f'{kind}' == 'beam'", "f-strings aren't allowed"),
    ("checked & True", "`&` \\(use `and`\\)"),
    ("lambda: 1", "lambdas aren't allowed"),
    ("$span > 6", "without `\\$`"),
    ("span >", "is not a valid expression"),
    ("spam > 6", "no variable 'spam' is defined"),
    ("2 ** 100000 > 1", "too large"),
    ("kind > 3", "failed: TypeError"),
    ("", "must be an expression"),
    (12, "must be an expression"),
])
def test_conditions_that_are_errors(condition, message):
    with pytest.raises(BlockError, match=message):
        holds(condition, span=7.5, kind="beam", members=[], checked=True)


def test_condition_names():
    assert condition_names("span > 6 and loads['floor'] or kind in kinds") == ["span", "loads", "kind", "kinds"]
    assert condition_names("span >") == []
    assert condition_names(True) == []


@needs_units
def test_unit_literals():
    import forallpeople as si

    si.environment("structural", top_level=False)
    span = 7.5 * si.m
    assert holds("span > 6 m", span=span)
    assert holds("span > 6000 mm and span < 25 ft", span=span)
    assert holds("w >= 2.4 kPa", w=2.5 * si.kPa)
    assert holds("10 in xs", xs=[10])  # `in` after a number is the operator


@needs_units
def test_an_unknown_unit_is_a_clear_error():
    with pytest.raises(BlockError, match="the unit literal '6 furlongz' could not be read"):
        holds("span > 6 furlongz", span=1.0)


# --- the document ------------------------------------------------------------------

def test_content_when_true_else_when_false(tmp_path):
    text, _ = render(tmp_path, """
        _vars: {span: 7.5}
        Checks:
          - _conditional:
              condition: span > 6
              content: Deflection governs.
              else: Strength governs.
          - _conditional_short:
              condition: span < 6
              content: Short span.
              else: Not a short span.
    """)
    assert "Deflection governs." in text and "Strength governs." not in text
    assert "Not a short span." in text and "Short span. " not in text + " "


def test_no_else_shows_nothing(tmp_path):
    text, _ = render(tmp_path, """
        _vars: {span: 3}
        Checks:
          - Before.
          - _conditional:
              condition: span > 6
              content: Deflection governs.
          - After.
    """)
    assert "Deflection" not in text and "Before. After." in text


def test_condition_reads_variables_set_above_and_skips_the_other_branch(tmp_path):
    text, _ = render(tmp_path, """
        Calc:
          - _py:
              echo: false
              source: |
                ratio = 0.8
          - _conditional:
              condition: ratio < 1.0
              content:
                - "OK: ratio {{ ratio }}"
              else:
                - _py:
                    echo: false
                    source: |
                      raise RuntimeError("the else branch ran")
    """)
    assert "OK: ratio 0.8" in text


def test_headings_in_content_continue_the_level(tmp_path):
    _, toc = render(tmp_path, """
        _vars: {kind: girder}
        Members:
          _conditional:
            condition: kind == "girder"
            content:
              Girder checks:
                Bearing: text
    """)
    assert [entry[:2] for entry in toc] == [[1, "Members"], [2, "Girder checks"], [3, "Bearing"]]


def test_a_missing_key_is_an_error(tmp_path):
    with pytest.raises(BlockError, match="needs `content`"):
        render(tmp_path, """
            Checks:
              - _conditional: {condition: "True"}
        """)


def test_an_unknown_key_is_an_error(tmp_path):
    with pytest.raises(BlockError, match="unknown key 'elif'"):
        render(tmp_path, """
            Checks:
              - _conditional: {condition: "True", content: a, elif: b}
        """)


def test_partials_scan_reads_the_condition_and_branches(tmp_path):
    from ymprint.partials import describe

    path = write(tmp_path / "part.yml", """
        Check:
          - _conditional:
              condition: span > limit
              content:
                - Heading inside: "{{ note }}"
    """)
    info = describe(path)
    assert {"span", "limit", "note"} <= {use.name for use in info.needs}
    assert "Heading inside" in info.headings


# --- what a branch can hold ----------------------------------------------------------

def test_a_branch_holds_any_content_including_blocks_and_other_conditionals(tmp_path):
    write(tmp_path / "project.ymprint.yml", """
        _data:
          note_part: parts/note.yml
    """)
    write(tmp_path / "parts" / "note.yml", """
        - "Partial says {{ kind }}."
    """)
    text, toc = render(tmp_path, """
        _vars: {span: 7.5, kind: girder, rows: [{Member: B1, M: 10}]}
        Checks:
          - _conditional:
              condition: span > 6
              content:
                - _py:
                    echo: false
                    source: |
                      ratio = span / 10
                - "Ratio {{ ratio }}."
                - _table:
                    data: $rows
                - _ul: [first bullet, second bullet]
                - _ol: [first step]
                - _note: A note box.
                - _p: A standalone paragraph.
                - _hrule:
                - _spacer: 6
                - _include: note_part
                - _textstyle: default
                - Inner heading:
                    - _conditional_kind:
                        condition: kind == "beam"
                        content: Beam branch.
                        else:
                          _conditional:
                            condition: kind == "girder"
                            content:
                              - Girder branch.
                              - _conditional:
                                  condition: ratio < 1
                                  content: Third level.
                            else: Neither.
                - _pagebreak:
                - After the break.
              else: Never shown.
    """)
    for expected in ["Ratio 0.75.", "B1", "first bullet", "second bullet", "first step", "A note box.",
                     "A standalone paragraph.", "Partial says girder.", "Girder branch.", "Third level.",
                     "After the break."]:
        assert expected in text, expected
    for absent in ["Never shown.", "Beam branch.", "Neither."]:
        assert absent not in text
    assert [entry[:2] for entry in toc] == [[1, "Checks"], [2, "Inner heading"]]


def test_a_branch_as_a_mapping_of_blocks(tmp_path):
    text, _ = render(tmp_path, """
        _vars: {ok: false}
        Checks:
          _conditional:
            condition: ok
            content:
              _p: Fine.
            else:
              _note: Not OK.
              _conditional_inner:
                condition: not ok
                content: Nested in a mapping branch.
    """)
    assert "Not OK." in text and "Nested in a mapping branch." in text and "Fine." not in text


def test_a_branch_from_a_variable(tmp_path):
    # As under a heading: a $var as content is a table.
    text, _ = render(tmp_path, """
        _vars:
          ok: true
          rows: [{Member: B7, Result: pass}]
        Checks:
          _conditional:
            condition: ok
            content: $rows
    """)
    assert "B7" in text and "pass" in text


def test_the_schema_accepts_any_content_in_a_branch():
    import jsonschema
    from ymprint.schema import document_schema

    schema = document_schema(Ymprint())
    document = {"Checks": [{"_conditional": {
        "condition": "a > 1",
        "content": [{"_py": {"source": "x = 1"}}, {"_conditional": {"condition": "x", "content": "deep"}},
                    {"_include": "part"}, {"_ul": ["a"]}, {"Heading": "text"}],
        "else": {"_conditional": {"condition": True, "content": {"_p": "p"}, "else": None}},
    }}]}
    jsonschema.validate(document, schema)
    bad = {"Checks": [{"_conditional": {"condition": "a", "content": "x", "elif": "y"}}]}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


# --- block occurrences ----------------------------------------------------------------

@pytest.mark.parametrize("span", [3, 9])
def test_the_skipped_branch_counts_its_blocks(tmp_path, span):
    """Whichever branch is built, the Nth `_p` is the same block, so an editor finds it."""
    from ymprint.errors import YmprintAuthoringError

    document = f"""
        _vars: {{span: {span}}}
        Checks:
          - _p: one
          - _conditional:
              condition: span > 6
              content:
                - _p: two
                - _conditional_inner:
                    condition: True
                    content: {{_p: three}}
              else:
                - _p: four
          - _p: {{content: five, style: no-such-style}}
    """
    with pytest.raises(YmprintAuthoringError) as info:
        render(tmp_path, document)
    assert (info.value.block_key, info.value.block_occurrence) == ("_p", 5)


def test_a_conditional_error_carries_its_occurrence(tmp_path):
    from ymprint.errors import YmprintAuthoringError

    with pytest.raises(YmprintAuthoringError) as info:
        render(tmp_path, """
            Checks:
              - _conditional: {condition: "True", content: a}
              - _conditional: {condition: "spam", content: b}
        """)
    assert (info.value.block_key, info.value.block_occurrence) == ("_conditional", 2)
