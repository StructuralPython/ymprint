"""ymprint.partials: what a partial takes and gives, read without running it; `ym partial`; the schema."""
import json
import pathlib
import textwrap

import jsonschema
import pytest
from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.errors import IncludeError
from ymprint.partials import catalog_for, describe, looks_like_partial, partials_in
from ymprint.schema import document_schema, project_partials, write_schema_file


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    write(root / "project.ymprint.yml", """
        _data:
          beam_check: ../library/beam_check.yml
          sign_off: ../library/sign_off.yml
          loads: loads.json
          settings: settings.yml
    """)
    write(root / "loads.json", '{"w": 3}')
    write(root / "settings.yml", "factor: 1.5\n")
    write(tmp_path / "library" / "beam_check.yml", """
        # Bending check for a simply supported beam.
        # Gives M_f and util.
        _data:
          calc: beam_check.py
        _vars:
          span: 6.0        # m, the clear span
          # kN/m,
          # factored
          w: 12.5
          caption: Bending moment diagram
          table:
            nested: 1      # not a parameter
        _content:
          - _hc:
              path: calc
          - "Utilisation {{ util }} with {{ F_y }} MPa steel. {{ caption }}"
    """)
    write(tmp_path / "library" / "beam_check.py", """
        import math
        from statistics import mean
        M_f = w * span**2 / 8
        util = M_f / (F_y * S_x)
        root = math.sqrt(util)
    """)
    write(tmp_path / "library" / "sign_off.yml", """
        _vars:
          engineer: TBD   # who signs
        Sign-off:
          - "Checked by {{ engineer }}"
    """)
    return root


def test_describe_reads_params_notes_and_about(project):
    info = describe(project.parent / "library" / "beam_check.yml")
    assert info.about == "Bending check for a simply supported beam. Gives M_f and util."
    assert [(p.name, p.default, p.note) for p in info.params] == [
        ("span", 6.0, "m, the clear span"),
        ("w", 12.5, "kN/m, factored"),
        ("caption", "Bending moment diagram", None),
        ("table", {"nested": 1}, None),
    ]
    assert [(u.name, u.where) for u in info.needs] == [("F_y", "_hc (beam_check.py)"), ("S_x", "_hc (beam_check.py)")]
    assert [u.name for u in info.creates] == ["M_f", "util", "root"]
    assert info.data == ["calc"]
    assert info.with_names() == ["span", "w", "caption", "table", "F_y", "S_x"]
    assert json.loads(json.dumps(info.to_dict()))["params"][0] == {"name": "span", "default": 6.0, "note": "m, the clear span"}


def test_known_names_are_not_needed(project):
    info = describe(project.parent / "library" / "beam_check.yml", known={"F_y"})
    assert [u.name for u in info.needs] == ["S_x"]


def test_scopes_in_code(tmp_path):
    partial = write(tmp_path / "p.yml", """
        - _py: |
            def area(b, h=depth):
                tmp = b * h
                return tmp * k
            sizes = [x * 2 for x in widths]
            total = sum(sizes)
            total += extra
            f = lambda q: q * scale
            class Section(Base):
                pass
        - _textstyle: small
        - "{% set local = 3 %}{{ local }} and {{ shown }}"
        - $given
        - "Result {{ total }}"
    """)
    info = describe(partial)
    assert [u.name for u in info.needs] == ["depth", "k", "widths", "extra", "scale", "Base", "shown", "given"]
    assert [u.name for u in info.creates] == ["area", "sizes", "total", "f", "Section"]


def test_headings_includes_and_namespaces(tmp_path):
    partial = write(tmp_path / "p.yml", """
        Checks for {{ member }}:
          - _include: {path: sign_off, namespace: so, with: {engineer: $who}}
          - _include_2: other
          - "{{ so.engineer }}"
    """)
    info = describe(partial)
    assert info.headings == ["Checks for {{ member }}"]
    assert info.includes == ["sign_off", "other"]
    assert [u.name for u in info.needs] == ["member", "who"]
    assert [u.name for u in info.creates] == ["so"]


def test_a_blocks_fields_are_not_headings(tmp_path):
    # `echo`, `caption`, `metrics`: a block's keys are its fields, at any depth.
    partial = write(tmp_path / "p.yml", """
        _vars:
          rows: []
        _content:
          - _py:
              echo: false
              source: |
                total = len(rows)
          - _table:
              data: $rows
              format: {Fee: "{:,.0f}"}
              caption: "{{ total }} rows"
          - _kpi:
              metrics:
                - {label: Rows, value: "{{ count }}"}
          - Summary:
              - Done.
    """)
    info = describe(partial)
    assert info.headings == ["Summary"]
    # Names in the fields are still found.
    assert [u.name for u in info.needs] == ["count"]
    assert [u.name for u in info.creates] == ["total"]


@pytest.mark.parametrize("name, text, message", [
    ("p.json", "{}", "must be a .yml"),
    ("p.yml", "", "is empty"),
    ("p.yml", "just text\n", "mapping or a list"),
    ("p.yml", "_vars: [1]\nA: b\n", "must be a mapping"),
    ("p.yml", "- _py: 'x = ('\n", "Python syntax error on line 1"),
])
def test_errors(tmp_path, name, text, message):
    with pytest.raises(IncludeError, match=message):
        describe(write(tmp_path / name, text))


def test_missing_file(tmp_path):
    with pytest.raises(IncludeError, match="Can't read"):
        describe(tmp_path / "nope.yml")


def test_which_data_are_partials(project):
    catalog = catalog_for(project)
    assert set(catalog.names()) == {"beam_check", "sign_off", "loads", "settings"}
    assert list(partials_in(catalog)) == ["beam_check", "sign_off"]
    assert not looks_like_partial(project / "project.ymprint.yml")


@pytest.mark.parametrize("text, partial", [
    ("- Some text\n- _hc: x = 1\n", True),
    ("_vars: {a: 1}\n_content: [text]\n", True),
    ("Loads:\n  - Dead load.\n  - Tables:\n    - {Item: 1, Where: Kitchen}\nNotes: a paragraph\n", True),
    # data: records, and lists beside other values (an extracted manufacturer table)
    ("source: {document: Guide, pages: [17]}\nnotes: [Factored.]\njoists:\n  - {series: NI-20, depth: 241}\n", False),
    ("- {series: NI-20, depth: 241}\n- {series: NI-40, depth: 302}\n", False),
    ("sizes: [9.5, 11.875]\nnotes: [Dressed sizes.]\n", False),
    ("factor: 1.5\n", False),
])
def test_partial_or_data_by_shape(tmp_path, text, partial):
    assert looks_like_partial(write(tmp_path / "f.yml", text)) is partial


def test_a_documents_own_data(project):
    document = write(project / "reports" / "r.yml", """
        _data:
          local_part: ../parts/local.yml
        Body: text
    """)
    write(project / "parts" / "local.yml", "- Some text\n")
    assert list(partials_in(catalog_for(document, document))) == ["beam_check", "local_part", "sign_off"]


def test_outside_a_project(tmp_path):
    assert catalog_for(tmp_path).names() == []


# --- the schema ---------------------------------------------------------------------------


@pytest.fixture
def app():
    return Ymprint(name="ym")


def test_schema_suggests_partials_and_their_parameters(project, app):
    schema = document_schema(app, partials=project_partials(project))
    jsonschema.Draft202012Validator.check_schema(schema)
    include = schema["patternProperties"]["^_include(_.+)?$"]["then"]
    offered = include["properties"]["path"]["anyOf"][0]
    assert offered["enum"] == ["beam_check", "sign_off"]
    assert offered["enumDescriptions"][0].startswith("Bending check for a simply supported beam.")
    (branch,) = [b for b in include["allOf"] if b["if"]["properties"]["path"]["const"] == "beam_check"]
    params = branch["then"]["properties"]["with"]["properties"]
    assert list(params) == ["span", "w", "caption", "table", "F_y", "S_x"]
    assert params["span"]["default"] == 6.0
    assert params["span"]["description"] == "m, the clear span Default: 6.0."
    assert "without setting it" in params["F_y"]["description"]

    validator = jsonschema.Draft202012Validator(schema)
    good = [
        {"Beam": [{"_include": {"path": "beam_check", "namespace": "b1", "with": {"span": 3, "F_y": 350}}}]},
        {"_include": "sign_off"},
        {"_include": "/abs/library/other.yml"},
    ]
    for document in good:
        assert list(validator.iter_errors(document)) == []
    assert list(validator.iter_errors({"_include": {"path": "beam_check", "wth": {}}}))


def test_schema_without_partials_is_unchanged(app):
    plain = document_schema(app)["patternProperties"]["^_include(_.+)?$"]["then"]
    assert "allOf" not in plain and "anyOf" not in plain["properties"]["path"]


def test_the_project_schema_file_has_them(project, app):
    target = project / "ym.schema.json"
    assert write_schema_file(app, target)
    schema = json.loads(target.read_text(encoding="utf-8"))
    assert "allOf" in schema["patternProperties"]["^_include(_.+)?$"]["then"]
    assert not write_schema_file(app, target)  # unchanged


def test_an_unreadable_partial_is_left_out(project, app):
    write(project.parent / "library" / "sign_off.yml", "- _py: 'x = ('\n")
    assert list(project_partials(project)) == ["beam_check"]


# --- `ym partial` ---------------------------------------------------------------------------


def run(app, project, *args):
    import os

    cwd = os.getcwd()
    os.chdir(project)
    try:
        return CliRunner().invoke(app.cli(), ["partial", *args])
    finally:
        os.chdir(cwd)


def test_cli_lists_partials(project, app):
    result = run(app, project)
    assert result.exit_code == 0, result.output
    assert "beam_check" in result.output and "sign_off" in result.output and "loads" not in result.output


def test_cli_describes_one(project, app):
    result = run(app, project, "beam_check")
    assert result.exit_code == 0, result.output
    for text in ("Parameters (with:)", "m, the clear span", "F_y", "in _hc (beam_check.py)", "M_f, util, root"):
        assert text in result.output


def test_cli_json(project, app):
    result = run(app, project, "beam_check", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["needs"][0] == {"name": "F_y", "where": "_hc (beam_check.py)"}
    listing = json.loads(run(app, project, "--json").output)
    assert list(listing) == ["beam_check", "sign_off"]


def test_cli_a_file(project, app):
    result = run(app, project, str(project.parent / "library" / "sign_off.yml"), "--json")
    assert json.loads(result.output)["params"] == [{"name": "engineer", "default": "TBD", "note": "who signs"}]


def test_cli_unknown_name(project, app):
    result = run(app, project, "nope")
    assert result.exit_code == 2
    assert "Partials here: beam_check, sign_off" in result.output


def test_cli_bad_partial(project, app):
    write(project.parent / "library" / "sign_off.yml", "- _py: 'x = ('\n")
    result = run(app, project, "sign_off")
    assert result.exit_code == 1
    assert "syntax error" in result.output


def test_the_daemon_says_which_sources_are_partials(project):
    from ymprint.app import default_app
    from ymprint.cli.daemon import project_info

    sources = {s["name"]: s["partial"] for s in project_info(default_app, {"path": str(project)})["sources"]}
    assert sources == {"beam_check": True, "sign_off": True, "loads": False, "settings": False}
