"""A document's top level must be a mapping: a list gives an authoring error, not a TypeError."""
import pytest
from typer.testing import CliRunner

from ymprint.cli.main import app
from ymprint.exceptions import YMPrintSyntaxException
from ymprint.render import load_source

runner = CliRunner()

LIST_DOC = """\
- _doc:
    page-size: letter
- _vars:
    engineer: CF
- Design:
    - Some text.
"""


def test_top_level_list_is_an_authoring_error(tmp_path):
    src = tmp_path / "note.yml"
    src.write_text(LIST_DOC)
    with pytest.raises(YMPrintSyntaxException) as info:
        load_source(src, None)
    message = str(info.value)
    assert "'note.yml' is a list at its top level" in message
    assert "- _doc:, - _vars:, - Design:" in message
    assert "Remove the '- '" in message


def test_top_level_scalar_is_an_authoring_error(tmp_path):
    src = tmp_path / "note.yml"
    src.write_text("Just a sentence.\n")
    with pytest.raises(YMPrintSyntaxException, match="single str at its top level"):
        load_source(src, None)


def test_convert_reports_a_top_level_list_without_a_traceback(tmp_path):
    src = tmp_path / "note.yml"
    src.write_text(LIST_DOC)
    result = runner.invoke(app, ["convert", str(src)])
    assert result.exit_code == 1
    assert "Traceback (most recent call last)" not in result.stdout
    assert "MutableSequence.pop" not in result.stdout
    assert "is a list at its top level" in " ".join(result.stdout.split())


def test_a_mapping_still_loads(tmp_path):
    src = tmp_path / "note.yml"
    src.write_text("_doc:\n  page-size: letter\nDesign:\n  - Some text.\n")
    assert list(load_source(src, None)) == ["_doc", "Design"]
