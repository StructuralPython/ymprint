"""`{{ }}` templates in the text fields of blocks that declare a schema."""
from typing import Annotated, Optional

import pytest
from pydantic import BaseModel
from reportlab.platypus import Paragraph

from ymprint import Ymprint
from ymprint.blocks import convert_blocks
from ymprint.blocks.models import BlockModel, CodeParams, PythonParams, TableParams
from ymprint.blocks.templating import Verbatim, render_text_fields
from ymprint.errors import BlockError

VARS = {"name": "B1", "span": 6, "beam": {"span": 6.0}}


def upper(text: str) -> str:
    return text.upper()


class Inner(BaseModel):
    label: str
    count: int = 0


class Params(BlockModel):
    title: str
    note: Optional[str] = None
    tags: list[str] = []
    headers: dict[str, str] = {}
    either: str | list[str] = ""
    code: Annotated[str, Verbatim()] = ""
    inner: Optional[Inner] = None
    number: float = 0


def test_every_text_field_is_rendered_and_nothing_else():
    value = Params(title="{a}", note="{b}", tags=["{c}"], headers={"k": "{d}"}, either=["{e}"],
                   code="{f}", inner=Inner(label="{g}"), number=1)
    out = render_text_fields(value, Params, upper)
    assert (out.title, out.note, out.tags, out.headers, out.either) == ("{A}", "{B}", ["{C}"], {"k": "{D}"}, ["{E}"])
    assert out.code == "{f}" and out.inner.label == "{G}" and out.number == 1
    assert value.title == "{a}"  # a copy: the validated value is untouched


def test_strings_without_a_brace_are_left_alone():
    value = Params(title="plain")
    assert render_text_fields(value, Params, lambda text: 1 / 0) is value


def test_a_plain_type_schema():
    assert render_text_fields("{x}", str, upper) == "{X}"
    assert render_text_fields("{x}", Annotated[str, Verbatim()], upper) == "{x}"
    assert render_text_fields(["{x}"], list[str], upper) == ["{X}"]


def test_code_and_row_styles_are_verbatim():
    code = render_text_fields(CodeParams(source="f'{{x}}'", caption="{{name}}"), CodeParams, upper)
    assert code.source == "f'{{x}}'" and code.caption == "{{NAME}}"
    assert render_text_fields(PythonParams(source="{{x}}"), PythonParams, upper).source == "{{x}}"
    table = render_text_fields(TableParams(data=[], row_style="{{row.x}}"), TableParams, upper)
    assert table.row_style == "{{row.x}}"


def capture(app):
    seen = []

    @app.block("_card", schema=Params)
    def card(block_key, value, context):
        seen.append(value)
        return []

    return seen


def test_a_declared_block_gets_its_text_rendered():
    app = Ymprint(plugin_blocks=False)
    seen = capture(app)
    context = {"vars": dict(VARS), "blocks": app.blocks}
    convert_blocks("_card", {"title": "Beam {{name}}", "tags": ["{{beam.span}} m"], "number": "$span"}, context)
    assert seen[0].title == "Beam B1" and seen[0].tags == ["6.0 m"] and seen[0].number == 6


def test_a_template_syntax_error_names_the_block():
    app = Ymprint(plugin_blocks=False)
    capture(app)
    with pytest.raises(BlockError, match=r"Block '_card': a \{\{ \}\} template has a syntax error"):
        convert_blocks("_card", {"title": "{{ name"}, {"vars": {}, "blocks": app.blocks})


def test_a_block_without_a_schema_gets_its_value_as_written():
    app = Ymprint(plugin_blocks=False)
    seen = []
    app.register_block("_raw", lambda key, value, context: seen.append(value) or [])
    convert_blocks("_raw", {"title": "{{name}}"}, {"vars": dict(VARS), "blocks": app.blocks})
    assert seen == [{"title": "{{name}}"}]


def pdf_text(path) -> str:
    from pypdf import PdfReader

    return " ".join(" ".join(page.extract_text().split()) for page in PdfReader(str(path)).pages)


def test_built_in_blocks_render_their_text(tmp_path):
    doc = tmp_path / "doc.yml"
    doc.write_text(
        "_vars:\n"
        "  name: B1\n"
        "  rows: [{a: 1}]\n"
        "Report:\n"
        "  - _blockquote: {quote: 'Quote {{name}}', attribution: 'Author {{name}}'}\n"
        "  - _note: 'Note {{name}}'\n"
        "  - _code: {source: \"f'{{x}}'\", caption: 'Code {{name}}'}\n"
        "  - _table: {data: $rows, headers: {a: 'Col {{name}}'}, caption: 'Table {{name}}'}\n"
        "  - _p: 'Para {{name}}'\n"
    )
    Ymprint(plugin_blocks=False).render(doc, mode="convert")
    text = pdf_text(doc.with_suffix(".pdf"))
    for expected in ["Quote B1", "Author B1", "Note B1", "Code B1", "Col B1", "Table B1", "Para B1", "f'{{x}}'"]:
        assert expected in text, (expected, text)
