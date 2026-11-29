"""`ymproj`: init, add, list, remove and edit, and the add hooks."""
import json
import pathlib
import textwrap

import pytest
from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.build import Build
from ymprint.scaffold import (
    ProjectConfig,
    ScaffoldError,
    add_file,
    eligible_files,
    folder_choice,
    guess_indent,
    init_project,
    list_project,
    remove_file,
)


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home folder with a git repository in it: tmp/home/repo."""
    home = tmp_path / "home"
    repo = home / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    return home.resolve()


@pytest.fixture
def repo(home):
    return home / "repo"


@pytest.fixture
def project(repo):
    """An empty project at the git root."""
    return init_project(repo)


def run(args, input=None, app=None):
    cli = (app or Ymprint()).project_cli()
    return CliRunner().invoke(cli, args, input=input, terminal_width=200)


def config_text(config: pathlib.Path) -> str:
    return config.read_text()


# --- init ----------------------------------------------------------------------------


def test_folder_choice_stops_at_the_git_root(repo):
    deep = repo / "a" / "b"
    deep.mkdir(parents=True)
    choice = folder_choice(deep)
    assert choice.folders == [deep, deep.parent, repo]
    assert choice.default == 2


def test_folder_choice_stops_at_home_without_git(home):
    folder = home / "notes" / "x"
    folder.mkdir(parents=True)
    choice = folder_choice(folder)
    assert choice.folders == [folder, folder.parent, home]
    assert choice.default == 0


def test_init_enter_picks_the_git_root(repo, monkeypatch):
    sub = repo / "calcs"
    sub.mkdir()
    monkeypatch.chdir(sub)
    result = run(["init"], input="\nn\n")
    assert result.exit_code == 0, result.output
    config = repo / "repo.ymprint.yml"
    assert config.exists()
    assert "_build:\n  documents: []" in config.read_text()
    assert not (repo / ".gitignore").exists()


def test_init_a_number_picks_that_folder_and_can_ignore_build(repo, monkeypatch):
    sub = repo / "calcs"
    sub.mkdir()
    monkeypatch.chdir(sub)
    result = run(["init", "--name", "bridge"], input="1\ny\n")
    assert result.exit_code == 0, result.output
    assert (sub / "bridge.ymprint.yml").exists()
    assert (sub / ".gitignore").read_text() == "build/\n"


def test_init_does_not_ask_about_gitignore_when_build_is_ignored(repo):
    (repo / ".gitignore").write_text("*.pyc\nbuild/\n")
    result = run(["init", str(repo)])
    assert result.exit_code == 0, result.output
    assert "gitignore" not in result.output


def test_init_stops_at_an_existing_project(project, repo):
    nested = repo / "sub"
    result = run(["init", str(nested)])
    assert result.exit_code == 1
    assert "already in a project" in result.output
    assert not nested.exists()
    assert run(["init", str(nested), "--force"], input="n\n").exit_code == 0
    assert (nested / "sub.ymprint.yml").exists()


def test_init_never_writes_a_second_config_in_one_folder(project, repo):
    with pytest.raises(ScaffoldError):
        init_project(repo, "other", force=True)


# --- add -----------------------------------------------------------------------------


@pytest.mark.parametrize("name, role, section", [
    ("doc.yml", None, "documents"),
    ("calc.py", None, "documents"),
    ("frame.py", "from", "from"),
    ("export.yml", "from", "from"),
    ("design.yml", "data", "data"),
    ("loads.csv", "data", "data"),
])
def test_add_writes_and_registers_each_kind(project, repo, name, role, section):
    app = Ymprint()
    path = repo / "work" / name
    result = add_file(app, project, path, data_name="frame" if role else None, role=role)
    assert path.exists()
    config = ProjectConfig(project).data
    if section == "documents":
        assert list(config["_build"]["documents"]) == [f"work/{name}"]
    elif section == "from":
        assert config["_data"]["frame"]["from"] == f"work/{name}"
    else:
        assert config["_data"]["frame"] == f"work/{name}"
        assert list(config["_build"]["documents"]) == []
    assert result.event.text == path.read_text()


def test_the_templates(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "reports" / "beam_check.yml")
    assert (repo / "reports" / "beam_check.yml").read_text().startswith("Beam check:\n")
    add_file(app, project, repo / "a" / "frame.py", data_name="frame", role="from")
    script = (repo / "a" / "frame.py").read_text()
    assert "from ymprint.project import data, publish" in script
    assert 'publish("frame", result)' in script
    add_file(app, project, repo / "a" / "calc.py")
    assert "publish(" not in (repo / "a" / "calc.py").read_text().split("import")[-1]
    add_file(app, project, repo / "a" / "caps.yml", data_name="caps", role="from")
    assert "_export: {}" in (repo / "a" / "caps.yml").read_text()


def test_a_producer_document_builds(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "a" / "frame.py", data_name="frame", role="from")
    add_file(app, project, repo / "a" / "caps.yml", data_name="caps", role="from")
    add_file(app, project, repo / "docs" / "report.yml")
    summary = Build(app, repo).run()
    assert summary.ok and summary.count("built") == 3


def test_a_glob_that_matches_is_not_added_to(repo):
    config = write(repo / "p.ymprint.yml", """\
        _build:
          documents:
            - 6-documentation/*.yml
    """)
    result = run(["add", str(repo / "6-documentation" / "report.yml")])
    assert result.exit_code == 0, result.output
    assert "already built by `_build.documents` entry `6-documentation/*.yml`" in result.output
    assert list(ProjectConfig(config).data["_build"]["documents"]) == ["6-documentation/*.yml"]


def test_add_never_overwrites(project, repo):
    existing = write(repo / "doc.yml", "Mine: [kept]\n")
    result = run(["add", str(existing)])
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert existing.read_text() == "Mine: [kept]\n"
    assert "doc.yml" not in config_text(project)


def test_a_clash_writes_nothing(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "design.yml", data_name="design", role="data")
    with pytest.raises(ScaffoldError, match="already declares 'design'"):
        add_file(app, project, repo / "design2.yml", data_name="design", role="data")
    assert not (repo / "design2.yml").exists()
    with pytest.raises(ScaffoldError, match="read from a file"):
        add_file(app, project, repo / "d.py", data_name="design", role="from")
    assert not (repo / "d.py").exists()


def test_several_producers_share_a_name(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "a.py", data_name="frame", role="from")
    add_file(app, project, repo / "b.py", data_name="frame", role="from")
    assert list(ProjectConfig(project).data["_data"]["frame"]["from"]) == ["a.py", "b.py"]


def test_notes_list_the_data_sources(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "4-design" / "design.yml", data_name="design", role="data")
    add_file(app, project, repo / "3-analysis" / "frame.py", data_name="frame", role="from")
    add_file(app, project, repo / "doc.yml", notes=True)
    text = (repo / "doc.yml").read_text()
    assert "#   design =  4-design/design.yml" in text
    assert "#   frame  <- 3-analysis/frame.py" in text
    assert "{{ design }} in text, $design in blocks" in text
    add_file(app, project, repo / "script.py", notes=True)
    script = (repo / "script.py").read_text()
    assert script.startswith('"""Script."""\n# Data sources')
    assert 'design = data("design")' in script


def test_add_with_no_project_starts_one(repo):
    path = repo / "calcs" / "beam.yml"
    result = run(["add", str(path)], input="\nn\n")
    assert result.exit_code == 0, result.output
    config = repo / "repo.ymprint.yml"
    assert "calcs/beam.yml" in config.read_text()
    assert path.exists()


def test_editing_keeps_comments_order_and_quotes(repo):
    config = write(repo / "p.ymprint.yml", """\
        # The bridge project.
        _style:
            headings: {color: "#0E2238"}  # navy
        _data:
            design: '4-design/design.yml'   # the member schedule
        _build:
            documents:
            - "6-documentation/intro.yml"
    """)
    add_file(Ymprint(), config, repo / "docs" / "report.yml")
    add_file(Ymprint(), config, repo / "frame.py", data_name="frame", role="from")
    assert config.read_text() == textwrap.dedent("""\
        # The bridge project.
        _style:
            headings: {color: "#0E2238"}  # navy
        _data:
            design: '4-design/design.yml'   # the member schedule
            frame:
                from: frame.py
        _build:
            documents:
            - "6-documentation/intro.yml"
            - docs/report.yml
    """)


def test_guess_indent():
    assert guess_indent("") == (2, 4, 2)
    assert guess_indent("a:\n    b: 1\nc:\n  - x\n") == (4, 4, 2)
    assert guess_indent("a:\n  b:\n  - x\n") == (2, 2, 0)


def test_a_flow_style_data_section_is_noted(repo):
    config = write(repo / "p.ymprint.yml", "_data: {design: d.yml}\n")
    result = add_file(Ymprint(), config, repo / "f.py", data_name="frame", role="from")
    assert any("flow style" in note for note in result.notes)
    data = ProjectConfig(config).data["_data"]
    assert data["design"] == "d.yml" and data["frame"]["from"] == "f.py"


def test_add_refuses_a_file_outside_the_project(project, home):
    with pytest.raises(ScaffoldError, match="outside the project"):
        add_file(Ymprint(), project, home / "elsewhere.yml")


# --- hooks ---------------------------------------------------------------------------


def test_before_add_can_change_the_path_and_vars(project, repo):
    app = Ymprint(starter_document="{title}:\n  - Hello.\n")

    @app.before_add
    def into_reports(event):
        event.path = event.project_root / "reports" / event.path.name
        event.vars["title"] = "Renamed"

    add_file(app, project, repo / "doc.yml")
    assert (repo / "reports" / "doc.yml").read_text() == "Renamed:\n  - Hello.\n"
    assert "reports/doc.yml" in config_text(project)


def test_before_add_can_cancel(project, repo):
    app = Ymprint()

    @app.before_add
    def no(event):
        event.cancel("Not on a Friday.")

    result = run(["add", str(repo / "doc.yml")], app=app)
    assert result.exit_code == 1
    assert "Not on a Friday." in result.output
    assert not (repo / "doc.yml").exists()
    assert "doc.yml" not in config_text(project)


def test_the_first_template_hook_with_text_wins_and_after_add_sees_it(project, repo):
    app = Ymprint()
    seen = []

    @app.add_template
    def skip(event):
        return None

    @app.add_template
    def house(event):
        return f"# {event.kind}\n{event.vars['title']}: []\n"

    @app.add_template
    def never(event):
        raise AssertionError("not reached")

    @app.after_add
    def record(event):
        seen.append(event.text)

    add_file(app, project, repo / "beam.yml")
    assert seen == ["# document\nBeam: []\n"]


def test_a_custom_apps_project_cli_uses_its_own_starter(project, repo):
    app = Ymprint(name="des", starter_document="{title}:\n  - Designed by des.\n")
    cli = app.project_cli()
    assert cli.info.name == "des"
    result = CliRunner().invoke(cli, ["add", str(repo / "note.yml")])
    assert result.exit_code == 0, result.output
    assert "Designed by des." in (repo / "note.yml").read_text()


# --- remove --------------------------------------------------------------------------


def test_remove_an_exact_path(project, repo):
    add_file(Ymprint(), project, repo / "docs" / "report.yml")
    result = run(["remove", str(repo / "docs" / "report.yml")])
    assert result.exit_code == 0, result.output
    assert "removed `docs/report.yml` from `_build.documents`" in result.output
    assert "docs/report.yml" not in config_text(project)
    assert (repo / "docs" / "report.yml").exists()


def test_remove_a_file_matched_by_a_glob_changes_nothing(repo):
    config = write(repo / "p.ymprint.yml", "_build:\n  documents:\n    - docs/*.yml\n")
    write(repo / "docs" / "a.yml", "A: [x]\n")
    before = config.read_text()
    result = run(["remove", str(repo / "docs" / "a.yml")])
    assert "still built" in result.output and "docs/*.yml" in result.output
    assert config.read_text() == before


def test_remove_a_producer(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "a.py", data_name="frame", role="from")
    add_file(app, project, repo / "b.py", data_name="frame", role="from")
    remove_file(app, project, repo / "a.py")
    assert list(ProjectConfig(project).data["_data"]["frame"]["from"]) == ["b.py"]
    remove_file(app, project, repo / "b.py")
    assert "frame" not in ProjectConfig(project).data["_data"]


def test_remove_drops_a_render_entry(repo):
    config = write(repo / "p.ymprint.yml", """\
        _render:
          calc.yml:
            for_each: "[1, 2]"
            as: n
    """)
    write(repo / "calc.yml", "Calc: [x]\n")
    result = remove_file(Ymprint(), config, repo / "calc.yml")
    assert result.changes == ["removed its `_render` entry"]
    assert "calc.yml" not in config.read_text()


def test_remove_warns_about_readers(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "frame.py", data_name="frame", role="from")
    records = repo / "build" / ".ym" / "deps.json"
    records.parent.mkdir(parents=True)
    records.write_text(json.dumps({"version": 1, "steps": {
        "docs/report.yml": {"data": ["frame", "design"]},
        "docs/other.yml": {"data": ["design"]},
    }}))
    result = run(["remove", str(repo / "frame.py")])
    assert "docs/report.yml (reads frame)" in result.output
    assert "other.yml" not in result.output


@pytest.mark.parametrize("answer, kept", [("y", False), ("n", True)])
def test_remove_delete_asks_first(project, repo, answer, kept):
    add_file(Ymprint(), project, repo / "doc.yml")
    result = run(["remove", str(repo / "doc.yml"), "--delete"], input=f"{answer}\n")
    assert result.exit_code == 0, result.output
    assert (repo / "doc.yml").exists() is kept


# --- edit ----------------------------------------------------------------------------


@pytest.fixture
def documents(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "4-design" / "design.yml", data_name="design", role="data")
    write(repo / "4-design" / "design.yml", "B01: {section: W310}\n")
    add_file(app, project, repo / "3-analysis" / "frame.py", data_name="frame", role="from")
    add_file(app, project, repo / "6-documentation" / "report.yml")
    write(repo / "notes" / "draft.yml", "Draft:\n  - An unregistered document.\n")
    write(repo / "notes" / "empty.yml", "")
    write(repo / "build" / "copy.yml", "Copy: [x]\n")
    write(repo / ".venv" / "lib.yml", "Lib: [x]\n")
    write(repo / "nested" / "n.ymprint.yml", "")
    write(repo / "nested" / "inner.yml", "Inner: [x]\n")
    (repo / "empty-folder").mkdir()
    return app


def test_the_eligible_files(documents, project, repo):
    found = eligible_files(documents, project).files
    assert {p.relative_to(repo).as_posix() for p in found} == {
        "3-analysis/frame.py", "6-documentation/report.yml", "notes/draft.yml",
    }


def test_edit_highlights_folders_with_documents(documents, repo, monkeypatch):
    monkeypatch.chdir(repo)
    result = run(["edit"], input="q\n")
    lines = result.output.splitlines()
    assert any("6-documentation/" in line and line.split()[0].isdigit() for line in lines)
    assert any("4-design/  (no documents)" in line for line in lines)
    assert not any(".venv" in line or "build/" in line for line in lines)


def test_choosing_a_file_opens_the_editor_and_live_mode(documents, repo, monkeypatch):
    import ymprint.cli.project as project_cli

    opened, live = [], []
    monkeypatch.setattr(project_cli, "open_in_editor", lambda path: opened.append(path) or "gedit")
    monkeypatch.setattr(project_cli, "run_live", lambda app, path, console=None: live.append(path) or 0)
    monkeypatch.chdir(repo)
    # Folders first: 3-analysis, 6-documentation, notes; pick 6-documentation, then report.yml.
    result = run(["edit"], input="2\n1\n")
    assert result.exit_code == 0, result.output
    assert opened == live == [repo / "6-documentation" / "report.yml"]

    opened.clear(), live.clear()
    result = run(["edit", "--no-live"], input="1\n1\n")
    assert opened == [repo / "3-analysis" / "frame.py"] and live == []


def test_add_edit_opens_the_new_document(project, repo, monkeypatch):
    import ymprint.cli.project as project_cli

    live = []
    monkeypatch.setattr(project_cli, "open_in_editor", lambda path: "gedit")
    monkeypatch.setattr(project_cli, "run_live", lambda app, path, console=None: live.append(path) or 0)
    assert run(["add", str(repo / "r.yml"), "--edit"]).exit_code == 0
    assert live == [repo / "r.yml"]
    run(["add", str(repo / "d.yml"), "--data", "d", "--edit"])
    assert live == [repo / "r.yml"]


# --- list ----------------------------------------------------------------------------


def test_list_shows_steps_status_and_sources(documents, project, repo):
    listing = list_project(documents, project)
    steps = {s.id: s for s in listing.steps}
    assert steps["3-analysis/frame.py"].origin == "from: frame"
    assert steps["6-documentation/report.yml"].origin == "_build"
    assert steps["6-documentation/report.yml"].status == "would build"
    sources = {s.name: s for s in listing.sources}
    assert sources["design"].exists and not sources["frame"].exists

    Build(documents, repo).run()
    listing = list_project(documents, project)
    assert {s.status for s in listing.steps} == {"up-to-date"}

    result = run(["list", "--project", str(repo)])
    assert result.exit_code == 0, result.output
    assert "6-documentation/report.yml" in result.output and "up-to-date" in result.output
    assert "<- 3-analysis/frame.py" in result.output


def test_list_shows_a_missing_step(project, repo):
    add_file(Ymprint(), project, repo / "doc.yml")
    (repo / "doc.yml").rename(repo / "moved.yml")
    result = run(["list", "--project", str(repo)])
    assert "cannot plan this project" in result.output
    # Exact paths that are missing are not steps, so they are not listed with a status.
    assert result.exit_code == 0
