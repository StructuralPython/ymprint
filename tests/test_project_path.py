"""The project's root on sys.path while the daemon or live mode renders one of its documents."""
import sys

import pytest

from ymprint import Ymprint
from ymprint import project_path
from ymprint.live_session import LiveSession


@pytest.fixture(autouse=True)
def clean():
    project_path.reset()
    yield
    project_path.reset()
    sys.modules.pop("beamlib", None)


def project(folder, load):
    """A project with beamlib.py at its root and notes/doc.yml importing it."""
    (folder / "notes").mkdir(parents=True)
    (folder / "proj.ymprint.yml").write_text("_data: {}\n")
    (folder / "beamlib.py").write_text(f"LOAD = {load}\n")
    doc = folder / "notes" / "doc.yml"
    doc.write_text("Doc:\n  - _py:\n      source: |\n        import beamlib\n        load = beamlib.LOAD\n  - \"{{ load }}\"\n")
    return doc


def render(doc):
    session = LiveSession(Ymprint(), doc, None, None)
    try:
        return session.render()
    finally:
        session.close()


def test_a_document_imports_a_module_at_its_project_root(tmp_path):
    result = render(project(tmp_path / "a", 4.2))
    assert result.error is None, result.error
    assert sys.path[0] == str((tmp_path / "a").resolve())
    assert sys.modules["beamlib"].LOAD == 4.2


def test_another_project_swaps_the_root_and_forgets_the_old_modules(tmp_path):
    a, b = project(tmp_path / "a", 4.2), project(tmp_path / "b", 9.9)
    assert render(a).error is None
    assert render(b).error is None
    assert str((tmp_path / "a").resolve()) not in sys.path
    assert sys.path[0] == str((tmp_path / "b").resolve())
    assert sys.modules["beamlib"].LOAD == 9.9


def test_outside_a_project_the_last_root_comes_off(tmp_path):
    assert render(project(tmp_path / "a", 1)).error is None
    loose = tmp_path / "loose.yml"
    loose.write_text("Doc:\n  - text\n")
    assert render(loose).error is None
    assert str((tmp_path / "a").resolve()) not in sys.path
    assert "beamlib" not in sys.modules


def test_a_root_already_on_sys_path_is_left_there(tmp_path, monkeypatch):
    doc = project(tmp_path / "a", 1)
    root = str((tmp_path / "a").resolve())
    monkeypatch.syspath_prepend(root)
    assert str(project_path.use_project_path(doc)) == root
    project_path.reset()
    assert root in sys.path  # not ours to take off


def test_an_edited_module_is_imported_again(tmp_path):
    doc = project(tmp_path / "a", 1)
    session = LiveSession(Ymprint(), doc, None, None)
    try:
        assert session.render().error is None
        assert sys.modules["beamlib"].LOAD == 1
        # Live mode watches the module it imported.
        assert (tmp_path / "a" / "beamlib.py").resolve() in session.input_watchers
        (tmp_path / "a" / "beamlib.py").write_text("LOAD = 2\n")
        assert session.render().error is None
        assert sys.modules["beamlib"].LOAD == 2
    finally:
        session.close()


def test_convert_finds_a_module_at_the_root(tmp_path):
    from typer.testing import CliRunner
    from ymprint.cli.main import build_cli

    doc = project(tmp_path / "a", 3)
    result = CliRunner().invoke(build_cli(Ymprint()), ["convert", str(doc)])
    assert result.exit_code == 0, result.output
    assert (doc.parent / "doc.pdf").exists()


def test_build_records_the_modules_a_document_imports(tmp_path):
    from ymprint.build import Build

    folder = tmp_path / "a"
    doc = project(folder, 5)

    def build():
        builder = Build(Ymprint(), folder)
        builder.run([doc])
        return builder

    first = build()
    assert first.results[doc.resolve()].status == "built", first.results[doc.resolve()].error
    record = first.records[next(iter(first.records))]
    assert "beamlib.py" in record["inputs"]
    assert build().results[doc.resolve()].status == "up-to-date"
    (folder / "beamlib.py").write_text("LOAD = 6\n")
    again = build().results[doc.resolve()]
    assert again.status == "built" and any("beamlib.py" in r for r in again.reasons)


def test_a_module_named_like_a_standard_one_is_warned_about_once(tmp_path, monkeypatch):
    doc = project(tmp_path / "a", 1)
    (tmp_path / "a" / "random.py").write_text("X = 1\n")
    said = []
    monkeypatch.setattr(project_path, "warn", said.append)
    project_path.use_project_path(doc)
    project_path.use_project_path(doc)
    assert len(said) == 1 and "random.py" in said[0] and "beamlib" not in said[0]


def test_an_editable_install_inside_the_project_is_left_alone(tmp_path, monkeypatch):
    doc = project(tmp_path / "a", 1)
    src = tmp_path / "a" / "src"
    (src / "officeapp").mkdir(parents=True)
    (src / "officeapp" / "__init__.py").write_text("NAME = 'office'\n")
    monkeypatch.syspath_prepend(str(src))  # as an editable install's .pth does
    import officeapp

    project_path.use_project_path(doc)
    assert sys.modules.get("officeapp") is officeapp
    assert (src / "officeapp" / "__init__.py").resolve() not in project_path.project_modules((tmp_path / "a").resolve())
    sys.modules.pop("officeapp", None)
