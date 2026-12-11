from typer.testing import CliRunner

from ymprint import __version__
from ymprint.app import Ymprint
from ymprint.cli.main import app

runner = CliRunner()


def test_ym_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"ymprint {__version__}"


def test_an_application_names_itself():
    result = runner.invoke(Ymprint(name="calcsheet").cli(), ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"calcsheet (ymprint {__version__})"


def test_commands_and_help_still_work():
    assert runner.invoke(app, []).exit_code in (0, 2)  # no args: help
    assert "convert" in runner.invoke(app, ["--help"]).output
    assert runner.invoke(app, ["schema"]).exit_code == 0
