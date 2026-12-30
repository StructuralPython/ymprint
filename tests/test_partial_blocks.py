"""Blocks made from partials: `_blocks` in the project config, and partial_block()."""
import io
import json
import os
import pathlib
import textwrap

import pymupdf
import pytest
from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.cli.daemon import run_daemon
from ymprint.errors import BlockError, IncludeError
from ymprint.partial_blocks import PartialBlockError, partial_block
from ymprint.schema import document_schema
from ymprint.partial_blocks import project_blocks

BEAM = """
    # Bending check for a simply supported beam.
    _vars:
      span: 6.0   # m, the clear span
      w: 10.0     # kN/m, the factored load
    _content:
      - _py:
          echo: false
          source: |
            M_f = w * span ** 2 / 8
      - "M_f = {{ M_f }} for {{ span }}"
"""


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    write(root / "project.ymprint.yml", """
        _data:
          beam_check: partials/beam_check.yml
        _blocks:
          _beamcheck: beam_check
    """)
    write(root / "partials" / "beam_check.yml", BEAM)
    return root


def render(root, document: str, app=None):
    source = write(root / "doc.yml", document)
    event = (app or Ymprint()).render(source, root / "doc.pdf")
    return event, root / "doc.pdf"


def pdf_text(path) -> str:
    with pymupdf.open(path) as pdf:
        return " ".join("".join(page.get_text() for page in pdf).split())


def test_fields_are_the_partials_vars_and_the_id_names_the_results(project):
    _, pdf = render(project, """
        Beam B01:
          - _beamcheck_b1: {span: 8, w: 12.5}
          - "After: {{ b1.M_f }} and {{ b1.span }}"
    """)
    text = pdf_text(pdf)
    assert "M_f = 100.0 for 8" in text
    assert "After: 100.0 and 8" in text


def test_defaults_fill_what_the_document_leaves_out(project):
    _, pdf = render(project, """
        A:
          - _beamcheck_a: {w: 8}
        B:
          - _beamcheck_b:
    """)
    text = pdf_text(pdf)
    assert "M_f = 36.0 for 6.0" in text
    assert "M_f = 45.0 for 6.0" in text


def test_without_an_id_nothing_leaks_into_the_document(project):
    _, pdf = render(project, """
        _vars:
          M_f: kept
        A:
          - _beamcheck: {span: 2, w: 2}
          - "Document's M_f: {{ M_f }}"
    """)
    text = pdf_text(pdf)
    assert "M_f = 1.0 for 2" in text
    assert "Document's M_f: kept" in text


def test_vars_takes_parameters_from_a_mapping_and_written_values_win(project):
    _, pdf = render(project, """
        _vars:
          b02: {span: 4.0, w: 3.0, colour: red}
        A:
          - _beamcheck_b2: {vars: $b02, w: 5}
    """)
    assert "M_f = 10.0 for 4.0" in pdf_text(pdf)


def test_an_unknown_name_is_an_error_naming_it(project):
    with pytest.raises(BlockError, match="spn"):
        render(project, "A:\n  - _beamcheck: {spn: 3}\n")


def test_a_parameter_without_a_default_is_required(project):
    write(project / "partials" / "beam_check.yml", BEAM.replace("w: 10.0 ", "w: ~   "))
    with pytest.raises(BlockError, match="w"):
        render(project, "A:\n  - _beamcheck: {span: 3}\n")
    _, pdf = render(project, "A:\n  - _beamcheck: {span: 2, w: 4}\n")
    assert "M_f = 2.0 for 2" in pdf_text(pdf)


def test_a_required_parameter_may_come_from_vars(project):
    write(project / "partials" / "beam_check.yml", BEAM.replace("w: 10.0 ", "w: ~   "))
    _, pdf = render(project, "_vars:\n  m: {w: 4}\nA:\n  - _beamcheck: {vars: $m, span: 2}\n")
    assert "M_f = 2.0 for 2" in pdf_text(pdf)


def test_a_dollar_var_parameter_passes_the_object(project):
    _, pdf = render(project, "_vars:\n  L: 4\nA:\n  - _beamcheck_x: {span: $L}\n  - '{{ x.span + 1 }}'\n")
    assert "M_f = 20.0 for 4" in pdf_text(pdf)
    assert " 5 " in f" {pdf_text(pdf)} "


def test_an_id_that_is_not_a_name_is_refused(project):
    with pytest.raises(BlockError, match="_beamcheck_b1"):
        render(project, "A:\n  - _beamcheck_1: {span: 3}\n")


def test_a_block_used_in_its_own_partial_reports_the_loop(project):
    write(project / "partials" / "beam_check.yml", BEAM + "      - _beamcheck_inner: {span: 1}\n")
    with pytest.raises(IncludeError, match="includes itself"):
        render(project, "A:\n  - _beamcheck: {span: 3}\n")


def test_headings_in_the_partial_sit_below_the_blocks_heading(project):
    write(project / "partials" / "beam_check.yml", "_vars:\n  x: 1\nInside:\n  - 'x is {{ x }}'\n")
    _, pdf = render(project, "Outer:\n  - _beamcheck: {x: 2}\n")
    with pymupdf.open(pdf) as doc:
        assert [(level, title) for level, title, *_ in doc.get_toc()] == [(1, "Outer"), (2, "Inside")]


def test_edits_to_the_partial_reach_the_next_render(project):
    render(project, "A:\n  - _beamcheck: {span: 3}\n")
    partial = project / "partials" / "beam_check.yml"
    write(partial, "_vars:\n  depth: 1  # m\nA note:\n  - 'depth {{ depth }}'\n")
    st = partial.stat()
    os.utime(partial, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    _, pdf = render(project, "A:\n  - _beamcheck: {depth: 9}\n")
    assert "depth 9" in pdf_text(pdf)


def test_the_partial_is_an_input_of_the_render(project):
    event, _ = render(project, "A:\n  - _beamcheck: {span: 3}\n")
    assert (project / "partials" / "beam_check.yml").resolve() in {p.resolve() for p in event.inputs}


def test_blocks_belong_in_the_project_config(project):
    with pytest.raises(Exception, match="project config"):
        render(project, "_blocks:\n  _x: beam_check\nA: text\n")


def test_a_code_that_clashes_with_a_built_in_block_is_refused(project):
    write(project / "project.ymprint.yml", "_data:\n  beam_check: partials/beam_check.yml\n_blocks:\n  _py: beam_check\n")
    with pytest.raises(PartialBlockError, match="already a block"):
        render(project, "A: text\n")


def test_a_bad_code_is_refused(project):
    write(project / "project.ymprint.yml", "_data:\n  beam_check: partials/beam_check.yml\n_blocks:\n  _beam_check: beam_check\n")
    with pytest.raises(PartialBlockError, match="isn't a block code"):
        render(project, "A: text\n")


def test_an_unknown_data_name_fails_only_documents_that_use_the_block(project):
    write(project / "project.ymprint.yml", "_blocks:\n  _beamcheck: nowhere\n")
    _, pdf = render(project, "A: plain text\n")
    assert "plain text" in pdf_text(pdf)
    with pytest.raises(Exception, match="nowhere"):
        render(project, "A:\n  - _beamcheck: {span: 3}\n")


def test_a_partial_with_a_vars_parameter_cant_be_a_block(project):
    write(project / "partials" / "beam_check.yml", "_vars:\n  vars: 1\nA: text\n")
    with pytest.raises(Exception, match="Rename the parameter"):
        render(project, "A:\n  - _beamcheck: {}\n")


def test_partial_block_registers_on_an_application(tmp_path):
    partial = write(tmp_path / "lib" / "beam_check.yml", BEAM)
    app = Ymprint()
    app.register_block("_beam", partial_block(partial, code="_beam"))
    _, pdf = render(tmp_path, "A:\n  - _beam_b: {span: 2, w: 2}\n  - '{{ b.M_f }}'\n", app=app)
    assert "M_f = 1.0 for 2" in pdf_text(pdf)


def test_the_schema_describes_the_block(project):
    schema = document_schema(Ymprint(), blocks=project_blocks(project))
    block = schema["$defs"]["block_beamcheck"]
    assert block["description"].startswith("Bending check for a simply supported beam.")
    assert block["x-ym-partial"] == str((project / "partials" / "beam_check.yml").resolve())
    fields = block["else"]["properties"]
    assert fields["span"]["description"] == "m, the clear span"
    assert fields["span"]["default"] == 6.0
    assert block["else"]["additionalProperties"] is False
    assert "null" in block["else"]["type"]
    assert "^_beamcheck(_.+)?$" in schema["patternProperties"]


def test_ym_schema_project_includes_the_blocks(project):
    result = CliRunner().invoke(Ymprint().cli(), ["schema", "--project", str(project)])
    assert result.exit_code == 0, result.output
    assert "block_beamcheck" in json.loads(result.stdout)["$defs"]


def test_the_daemon_lists_the_projects_blocks(project):
    stdin = io.StringIO(json.dumps({"id": 1, "cmd": "project", "path": str(project)}) + "\n")
    stdout = io.StringIO()
    run_daemon(Ymprint(), stdin=stdin, stdout=stdout, watch=False)
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert "partial_blocks" in events[0]["features"]
    reply = next(e for e in events if e.get("id") == 1)
    assert reply["blocks"] == [{
        "code": "_beamcheck", "source": "beam_check", "params": ["span", "w"], "problem": None,
        "path": str((project / "partials" / "beam_check.yml").resolve()),
    }]


def ymproj(args, cwd, monkeypatch):
    monkeypatch.chdir(cwd)
    return CliRunner().invoke(Ymprint().project_cli(), args, terminal_width=200)


def test_ymproj_block_adds_lists_and_removes(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    write(root / "proj.ymprint.yml", "_build:\n  documents: []\n")
    write(root / "partials" / "deck-check.yml", BEAM)
    result = ymproj(["block", "partials/deck-check.yml"], root, monkeypatch)
    assert result.exit_code == 0, result.output
    config = (root / "proj.ymprint.yml").read_text()
    assert "deck_check: partials/deck-check.yml" in config
    assert "_deckcheck: deck_check" in config
    listed = ymproj(["block"], root, monkeypatch)
    assert "_deckcheck  from deck_check" in listed.output and "span, w" in listed.output
    clash = ymproj(["block", "partials/deck-check.yml", "--code", "_py"], root, monkeypatch)
    assert clash.exit_code != 0 and "already a block" in clash.output
    removed = ymproj(["block", "--remove", "_deckcheck"], root, monkeypatch)
    assert removed.exit_code == 0, removed.output
    config = (root / "proj.ymprint.yml").read_text()
    assert "_blocks" not in config and "deck_check: partials/deck-check.yml" in config


def test_ymproj_block_uses_an_existing_data_name(project, monkeypatch):
    write(project / "project.ymprint.yml", "_data:\n  bc: partials/beam_check.yml  # the check\n")
    result = ymproj(["block", "partials/beam_check.yml", "-c", "_beam"], project, monkeypatch)
    assert result.exit_code == 0, result.output
    config = (project / "project.ymprint.yml").read_text()
    assert "bc: partials/beam_check.yml  # the check" in config
    assert "_beam: bc" in config


def test_removing_the_partial_removes_its_block(project, monkeypatch):
    result = ymproj(["remove", "partials/beam_check.yml"], project, monkeypatch)
    assert result.exit_code == 0, result.output
    assert "_beamcheck" not in (project / "project.ymprint.yml").read_text()


def test_the_daemon_makes_and_removes_a_block(tmp_path):
    root = tmp_path / "proj"
    write(root / "proj.ymprint.yml", "_build:\n  documents: []\n")
    partial = write(root / "partials" / "beam_check.yml", BEAM)
    requests = [
        {"id": 1, "cmd": "block", "path": str(partial), "code": "_beamcheck"},
        {"id": 2, "cmd": "block", "path": str(partial), "code": "_py"},
        {"id": 3, "cmd": "block", "path": str(root), "remove": "_beamcheck"},
    ]
    stdin = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    stdout = io.StringIO()
    run_daemon(Ymprint(), stdin=stdin, stdout=stdout, watch=False)
    events = {e.get("id"): e for e in (json.loads(line) for line in stdout.getvalue().splitlines())}
    assert events[1]["event"] == "blocked" and events[1]["source"] == "beam_check" and events[1]["params"] == ["span", "w"]
    assert events[2]["event"] == "error" and "already a block" in events[2]["message"]
    assert events[3]["event"] == "blocked"
    assert "_blocks" not in (root / "proj.ymprint.yml").read_text()


def test_ymproj_block_refuses_a_data_file(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    write(root / "proj.ymprint.yml", "_build:\n  documents: []\n")
    write(root / "loads.yml", "floor: {D: 2.4, L: 1.9}\n")
    result = ymproj(["block", "loads.yml"], root, monkeypatch)
    assert result.exit_code != 0 and "doesn't look like a partial" in result.output
