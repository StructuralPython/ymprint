"""Tests for the project root and named data sources (`_data`)."""
import json
import pathlib
import shutil
import textwrap

import pymupdf as mu
import pytest

from ymprint import Ymprint
from ymprint.data_sources import (
    DataCatalog, DataSourceError, DocumentVars, load_file, register_loader,
)
from ymprint.errors import YmprintAuthoringError

TEST_DATA = pathlib.Path(__file__).parent / "test-data"


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))
    return path


def pdf_text(path) -> str:
    return "".join(page.get_text() for page in mu.open(path))


@pytest.fixture
def project(tmp_path):
    """A project config at the root, data in one folder, a document two folders deep."""
    write(tmp_path / "project.ymprint.yml", """
        _data:
          design: 4-design/design.yml
          sections: 1-reference/sections.json
    """)
    write(tmp_path / "4-design" / "design.yml", """
        B01: {section: W310x74}
        B02: {section: W250x58}
    """)
    write(tmp_path / "1-reference" / "sections.json", json.dumps({"W310x74": {"Zx": 1160}}))
    doc = write(tmp_path / "5-validation" / "beams" / "calc.yml", """
        Beam B01:
          - "Section: {{ design.B01.section }}"
    """)
    return tmp_path, doc


def test_document_reads_data_by_name_from_any_cwd(project, monkeypatch, tmp_path_factory):
    root, doc = project
    for cwd in (root, doc.parent, tmp_path_factory.mktemp("elsewhere")):
        monkeypatch.chdir(cwd)
        event = Ymprint().render(doc, cwd / "out.pdf")
        assert "Section: W310x74" in pdf_text(cwd / "out.pdf")
        assert event.project_root == root.resolve()


def test_data_is_a_python_global_in_py_blocks(project):
    root, doc = project
    write(doc, """
        Beam:
          - _py:
              echo: false
              source: |
                Z_x = sections[design["B01"]["section"]]["Zx"]
                root = ym.project_root.name
                where = ym.path("design").relative_to(ym.project_root).as_posix()
          - "Zx = {{ Z_x }} in {{ root }} from {{ where }}"
    """)
    Ymprint().render(doc, root / "out.pdf")
    assert f"Zx = 1160 in {root.name} from 4-design/design.yml" in pdf_text(root / "out.pdf")


def test_sources_load_lazily_and_reads_are_recorded(project):
    root, doc = project
    # A source that is declared but never used is never read, even if its file
    # is missing.
    write(root / "project.ymprint.yml", """
        _data:
          design: 4-design/design.yml
          sections: 1-reference/sections.json
          missing: nowhere.yml
    """)
    event = Ymprint().render(doc, root / "out.pdf")
    assert event.inputs == {(root / "4-design" / "design.yml").resolve()}


def test_using_a_missing_data_file_is_an_authoring_error(project):
    root, doc = project
    (root / "4-design" / "design.yml").unlink()
    with pytest.raises(DataSourceError, match="Data file not found"):
        Ymprint().render(doc, root / "out.pdf")


def test_document_data_resolves_against_the_document_and_overrides_config(project):
    root, doc = project
    write(doc.parent / "local-design.yml", "B01: {section: HSS}\n")
    write(doc, """
        _data:
          design: local-design.yml
        Beam:
          - "Section: {{ design.B01.section }}"
    """)
    Ymprint().render(doc, root / "out.pdf")
    assert "Section: HSS" in pdf_text(root / "out.pdf")


def test_var_with_a_data_source_name_is_an_error(project):
    root, doc = project
    write(doc, """
        _vars:
          design: 1
        Beam:
          - text
    """)
    with pytest.raises(YmprintAuthoringError, match="'design'.*also a `_data` source"):
        Ymprint().render(doc, root / "out.pdf")


def test_runtime_vars_take_precedence_over_data(project):
    root, doc = project
    app = Ymprint()

    @app.before_render
    def inject(event):
        event.vars["design"] = {"B01": {"section": "injected"}}

    app.render(doc, root / "out.pdf")
    assert "Section: injected" in pdf_text(root / "out.pdf")


def test_one_render_cannot_change_the_data_the_next_one_sees(project):
    root, doc = project
    write(doc, """
        Beam:
          - _py:
              echo: false
              source: |
                design["B01"]["section"] = "mutated"
          - "Section: {{ design.B01.section }}"
    """)
    other = write(doc.parent / "other.yml", """
        Other:
          - "Section: {{ design.B01.section }}"
    """)
    Ymprint().render(doc, root / "a.pdf")
    Ymprint().render(other, root / "b.pdf")
    assert "Section: mutated" in pdf_text(root / "a.pdf")
    assert "Section: W310x74" in pdf_text(root / "b.pdf")


def test_without_a_project_config_the_root_is_the_document_folder(tmp_path):
    doc = write(tmp_path / "sub" / "doc.yml", """
        _data:
          values: values.yml
        Doc:
          - _py:
              echo: false
              source: |
                root = str(ym.project_root)
          - "{{ values.a }} {{ root }}"
    """)
    write(tmp_path / "sub" / "values.yml", "a: 42\n")
    event = Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert event.project_root == doc.parent.resolve()
    assert "42" in pdf_text(tmp_path / "out.pdf")


def test_data_entries_can_be_used_as_block_variables(project):
    root, doc = project
    seen = {}
    app = Ymprint()

    @app.block("_show")
    def show(block_key, block_value, context):
        seen["value"] = block_value
        return []

    write(doc, """
        Beam:
          - _show: $design
    """)
    app.render(doc, root / "out.pdf")
    assert seen["value"]["B01"]["section"] == "W310x74"


@pytest.mark.parametrize("declaration, message", [
    ("[a, b]", "must be a mapping"),
    ("{1bad: x.yml}", "not a valid variable name"),
    ("{ym: x.yml}", "reserved"),
    ("{d: {loader: json}}", "needs a `path`"),
    ("{d: {path: x.yml, glob: true}}", "unknown option"),
])
def test_invalid_declarations(tmp_path, declaration, message):
    doc = write(tmp_path / "doc.yml", f"_data: {declaration}\nDoc:\n  - text\n")
    with pytest.raises(DataSourceError, match=message):
        Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)


def test_custom_loader(tmp_path):
    register_loader("lines", lambda path: path.read_text().split(), override=True)
    write(tmp_path / "members.txt", "B01 B02 B03\n")
    doc = write(tmp_path / "doc.yml", """
        _data:
          members: {path: members.txt, loader: lines}
        Doc:
          - "{{ members | length }} members"
    """)
    Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert "3 members" in pdf_text(tmp_path / "out.pdf")


def test_unknown_extension_needs_a_loader(tmp_path):
    write(tmp_path / "x.toml", "a = 1\n")
    doc = write(tmp_path / "doc.yml", "_data: {x: x.toml}\nDoc:\n  - '{{ x }}'\n")
    with pytest.raises(DataSourceError, match="No loader"):
        Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)


def test_load_file_returns_fresh_copies_and_rereads_changed_files(tmp_path):
    path = write(tmp_path / "d.yml", "a: [1]\n")
    first = load_file(path)
    first["a"].append(2)
    assert load_file(path) == {"a": [1]}
    write(path, "a: [1, 2, 3]\n")
    assert load_file(path) == {"a": [1, 2, 3]}


def test_document_vars_resolve_lazily(tmp_path):
    write(tmp_path / "d.yml", "a: 1\n")
    catalog = DataCatalog.from_config([], {"d": "d.yml"}, tmp_path)
    variables = DocumentVars({"x": 1}, catalog=catalog)
    assert "d" in variables and "d" not in list(variables)
    assert catalog.reads == {}
    assert variables.get("d") == {"a": 1}
    assert variables.get("nope", "default") == "default"
    assert list(catalog.reads) == ["d"]


def test_loadjson_reads_through_the_cache_and_is_recorded(tmp_path):
    write(tmp_path / "data.json", json.dumps({"x": 5}))
    doc = write(tmp_path / "doc.yml", """
        Doc:
          - _loadjson:
              path: data.json
          - "x = {{ x }}"
    """)
    event = Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert "x = 5" in pdf_text(tmp_path / "out.pdf")
    assert event.inputs == {(tmp_path / "data.json").resolve()}


# --- one path rule: backgrounds -------------------------------------------------

def background_config(background: str) -> str:
    return f"""
        _doc:
          templates:
            default:
              margins: {{top: 72, left: 72, right: 72, bottom: 72}}
              background: {background}
    """


def test_config_background_without_relative_to_resolves_against_the_config(tmp_path, monkeypatch):
    shutil.copy(TEST_DATA / "background_first_page.pdf", tmp_path / "bg.pdf")
    write(tmp_path / "project.ymprint.yml", background_config("{filepath: bg.pdf}"))
    doc = write(tmp_path / "docs" / "deep" / "doc.yml", "Doc:\n  - text\n")
    monkeypatch.chdir(doc.parent)
    Ymprint().render(doc, tmp_path / "out.pdf")
    assert (tmp_path / "out.pdf").exists()


def test_document_background_without_relative_to_resolves_against_the_document(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    shutil.copy(TEST_DATA / "background_first_page.pdf", tmp_path / "docs" / "bg.pdf")
    doc = write(tmp_path / "docs" / "doc.yml", textwrap.dedent(background_config("{filepath: bg.pdf}")) + "Doc:\n  - text\n")
    monkeypatch.chdir(tmp_path)
    Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert (tmp_path / "out.pdf").exists()


# --- CSV and Excel ---------------------------------------------------------------


def test_csv_rows_keyed_by_header_with_numbers_converted(tmp_path):
    path = write(tmp_path / "loads.csv", """\
        case, w ,P,note
        D,12.5,40,
        L,18,25,"roof, snow"

        W,-3e1,,W310x39
    """)
    assert load_file(path) == [
        {"case": "D", "w": 12.5, "P": 40, "note": None},
        {"case": "L", "w": 18, "P": 25, "note": "roof, snow"},
        {"case": "W", "w": -30.0, "P": None, "note": "W310x39"},
    ]


def test_csv_reads_a_byte_order_mark_and_pads_short_rows(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("﻿a,b\n1\n".encode("utf-8"))
    assert load_file(path) == [{"a": 1, "b": None}]


def test_empty_csv_is_no_rows(tmp_path):
    assert load_file(write(tmp_path / "a.csv", "\n\n")) == []


@pytest.mark.parametrize("text, message", [
    ("a,,b\n1,2,3\n", "column 2 of the header row has no name"),
    ("a,a\n1,2\n", "names 'a' more than once"),
    ("a,b\n1,2,3\n", "row 2 has more values than the header has columns"),
])
def test_bad_csv_tables_say_what_is_wrong(tmp_path, text, message):
    with pytest.raises(DataSourceError, match=message):
        load_file(write(tmp_path / "a.csv", text))


def test_csv_source_in_a_document(tmp_path):
    write(tmp_path / "loads.csv", "case,w\nD,12.5\nL,18\n")
    doc = write(tmp_path / "doc.yml", """
        _data: {loads: loads.csv}
        Doc:
          - "{{ loads | length }} cases, D is {{ loads[0].w }}"
    """)
    Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert "2 cases, D is 12.5" in pdf_text(tmp_path / "out.pdf")


def workbook(path, sheets):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_xlsx_is_a_mapping_of_sheets_to_rows(tmp_path):
    path = workbook(tmp_path / "loads.xlsx", {
        "ULS": [["case", "w"], ["1.25D+1.5L", 17.1], [None, None], ["1.4D", 9]],
        "Empty": [],
    })
    assert load_file(path) == {
        "ULS": [{"case": "1.25D+1.5L", "w": 17.1}, {"case": "1.4D", "w": 9}],
        "Empty": [],
    }


def test_xlsx_formula_without_a_saved_result_is_an_error(tmp_path):
    path = workbook(tmp_path / "f.xlsx", {"S": [["a", "b"], [1, "=A2*2"]]})
    with pytest.raises(DataSourceError, match=r"sheet 'S', cell B2 holds the formula =A2\*2"):
        load_file(path)


def test_xlsx_without_openpyxl_says_how_to_install_it(tmp_path, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_openpyxl(name, *args, **kwargs):
        if name.startswith("openpyxl"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    path = tmp_path / "x.xlsx"
    path.write_bytes(b"")
    monkeypatch.setattr(builtins, "__import__", no_openpyxl)
    with pytest.raises(DataSourceError, match=r"ymprint\[xlsx\]"):
        load_file(path)


def test_a_data_error_in_a_py_block_is_reported_as_it_is(tmp_path):
    write(tmp_path / "a.csv", "a,a\n1,2\n")
    doc = write(tmp_path / "doc.yml", """
        _data: {a: a.csv}
        Doc:
          - _py:
              source: rows = a
    """)
    with pytest.raises(DataSourceError, match="names 'a' more than once"):
        Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)


def test_an_undefined_name_in_text_is_an_authoring_error(tmp_path):
    from ymprint.errors import TextTemplateError

    doc = write(tmp_path / "doc.yml", """
        Doc:
          - "Reactions from {{ DN02.title }}."
    """)
    with pytest.raises(TextTemplateError, match="'DN02' is undefined in the text 'Reactions from"):
        Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)


# --- `{{ }}` in `_vars` values ------------------------------------------------------


def test_a_vars_value_can_take_its_value_from_data(tmp_path):
    write(tmp_path / "p.ymprint.yml", "_data:\n  project: project.yml\n")
    write(tmp_path / "project.yml", "name: Riverside Footbridge\nnumber: NS-131\n")
    doc = write(tmp_path / "note.yml", """
        _vars:
          name: "{{ project.name }}"
          ref: "{{ project.number }}/{{ name | upper }}"
          rows: ["{{ name }}", 2]
          plain: 7
        Note:
          - "{{ name }} | {{ ref }} | {{ rows[0] }} {{ rows[1] }} | {{ plain + 1 }}"
    """)
    Ymprint().render(doc, tmp_path / "note.pdf")
    assert "Riverside Footbridge | NS-131/RIVERSIDE FOOTBRIDGE | Riverside Footbridge 2 | 8" in pdf_text(tmp_path / "note.pdf")


def test_a_vars_value_with_an_unknown_name_is_an_authoring_error(tmp_path):
    doc = write(tmp_path / "note.yml", """
        _vars:
          name: "{{ projcet.name }}"
        Note:
          - "{{ name }}"
    """)
    with pytest.raises(YmprintAuthoringError, match="projcet"):
        Ymprint().render(doc, tmp_path / "note.pdf")


def test_runtime_vars_win_over_a_templated_vars_value(tmp_path):
    doc = write(tmp_path / "note.yml", """
        _vars:
          name: "{{ missing.name }}"
        Note:
          - "Name: {{ name }}"
    """)
    Ymprint().render(doc, tmp_path / "note.pdf", vars={"name": "Given"})
    assert "Name: Given" in pdf_text(tmp_path / "note.pdf")


def test_a_form_field_is_filled_from_a_templated_vars_value(tmp_path):
    background = mu.open()
    page = background.new_page(width=595, height=842)
    widget = mu.Widget()
    widget.field_name = "name"
    widget.field_type = mu.PDF_WIDGET_TYPE_TEXT
    widget.rect = mu.Rect(40, 20, 400, 40)
    page.add_widget(widget)
    background.save(tmp_path / "sheet.pdf")
    write(tmp_path / "p.ymprint.yml", """
        _doc:
          templates:
            default:
              margins: {top: 72, left: 72, right: 72, bottom: 72}
              background:
                filepath: sheet.pdf
        _data:
          project: project.yml
    """)
    write(tmp_path / "project.yml", "name: Riverside Footbridge\n")
    doc = write(tmp_path / "note.yml", """
        _vars:
          name: "{{ project.name }}"
        Note:
          - Body text.
    """)
    Ymprint().render(doc, tmp_path / "note.pdf")
    assert "Riverside Footbridge" in pdf_text(tmp_path / "note.pdf")
