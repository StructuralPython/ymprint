"""`ymproj`: init, add, list, remove and edit, and the add hooks."""
import json
import pathlib
import textwrap

import pytest
from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.build import Build
from ymprint.scaffold import (
    ExistingProjectError,
    ProjectConfig,
    ScaffoldError,
    add_file,
    apply_schema,
    eligible_files,
    folder_choice,
    guess_indent,
    init_project,
    list_project,
    plan_schema,
    project_configs_below,
    remove_file,
    rename_file,
    rename_folder,
)


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))
    return path


def body(path: pathlib.Path) -> str:
    """A new document's text after the line that points editors at the schema."""
    first, rest = path.read_text().split("\n", 1)
    assert first.startswith("# yaml-language-server: $schema="), first
    return rest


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
    # There is no way to nest one: a project holds one project config.
    assert run(["init", str(nested), "--force"], input="n\n").exit_code != 0
    assert not nested.exists()


def test_init_never_writes_a_second_config_in_one_folder(project, repo):
    with pytest.raises(ScaffoldError):
        init_project(repo, "other")


def test_init_stops_above_an_existing_project(tmp_path):
    inner = tmp_path / "jobs" / "1701"
    init_project(inner)
    with pytest.raises(ExistingProjectError) as caught:
        init_project(tmp_path / "jobs")
    assert caught.value.inside and caught.value.config == inner / "1701.ymprint.yml"
    assert "inside this folder" in str(caught.value)
    assert not (tmp_path / "jobs" / "jobs.ymprint.yml").exists()
    result = run(["init", str(tmp_path)], input="n\n")
    assert result.exit_code == 1
    assert "can't contain another" in result.output
    assert list(tmp_path.glob("*.ymprint.yml")) == []


def test_init_ignores_project_configs_in_skipped_folders(tmp_path):
    # Hidden folders, environments and build output are no part of a project.
    for folder in (".cache", ".venv", "node_modules", "build"):
        write(tmp_path / "here" / folder / "x" / "copy.ymprint.yml", "")
    # A virtual environment by any name: an installed package may ship a fixture.
    write(tmp_path / "here" / "env" / "pyvenv.cfg", "home = /usr/bin\n")
    write(tmp_path / "here" / "env" / "Lib" / "site-packages" / "pkg" / "fixture.ymprint.yml", "")
    assert project_configs_below(tmp_path / "here") == []
    assert init_project(tmp_path / "here").exists()


def test_project_configs_below_lists_them_all(tmp_path):
    write(tmp_path / "a" / "a.ymprint.yml", "")
    write(tmp_path / "b" / "deep" / "b.ymprint.yml", "")
    assert project_configs_below(tmp_path) == [tmp_path / "a" / "a.ymprint.yml", tmp_path / "b" / "deep" / "b.ymprint.yml"]
    with pytest.raises(ExistingProjectError) as caught:
        init_project(tmp_path)
    assert "(and 1 more)" in str(caught.value)


def test_a_config_in_the_folder_itself_is_not_below_it(tmp_path):
    write(tmp_path / "top.ymprint.yml", "")
    assert project_configs_below(tmp_path) == []



# --- add -----------------------------------------------------------------------------


@pytest.mark.parametrize("name, role, section", [
    ("doc.yml", None, "documents"),
    ("calc.py", None, "documents"),
    ("frame.py", "from", "from"),
    ("export.yml", "from", "from"),
    ("design.yml", "data", "data"),
    ("loads.json", "data", "data"),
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
    assert body(repo / "reports" / "beam_check.yml").startswith("Beam check:\n")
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
    assert body(repo / "reports" / "doc.yml") == "Renamed:\n  - Hello.\n"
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
    assert seen == ["# yaml-language-server: $schema=ym.schema.json\n# document\nBeam: []\n"]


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


# --- rename --------------------------------------------------------------------------


def test_rename_an_exact_path(project, repo):
    add_file(Ymprint(), project, repo / "docs" / "report.yml")
    result = run(["rename", str(repo / "docs" / "report.yml"), "summary"])
    assert result.exit_code == 0, result.output
    assert "Renamed docs/report.yml to docs/summary.yml." in result.output
    assert (repo / "docs" / "summary.yml").exists() and not (repo / "docs" / "report.yml").exists()
    documents = list(ProjectConfig(project).data["_build"]["documents"])
    assert "docs/summary.yml" in documents and "docs/report.yml" not in documents


def test_rename_updates_data_producers_and_render(repo):
    config = write(repo / "p.ymprint.yml", """\
        _data:
          loads: ./inputs/loads.csv  # the loads
          frame:
            from: [a.py, b.py]
          design:
            path: design.yml
        _render:
          calc.yml:
            for_each: "[1, 2]"
            as: n
          other.yml: {}
    """)
    for f in ["inputs/loads.csv", "a.py", "b.py", "design.yml", "calc.yml", "other.yml"]:
        write(repo / f, "x: 1\n")
    app = Ymprint()
    rename_file(app, config, repo / "inputs" / "loads.csv", repo / "inputs" / "wind.csv")
    rename_file(app, config, repo / "a.py", repo / "src" / "a2.py")
    rename_file(app, config, repo / "design.yml", repo / "design2.yml")
    result = rename_file(app, config, repo / "calc.yml", repo / "beam.yml")
    assert result.changes == ["`_render` entry `calc.yml` is now `beam.yml`"]
    data = ProjectConfig(config).data
    assert data["_data"]["loads"] == "./inputs/wind.csv"
    assert list(data["_data"]["frame"]["from"]) == ["src/a2.py", "b.py"]
    assert data["_data"]["design"]["path"] == "design2.yml"
    assert list(data["_render"]) == ["beam.yml", "other.yml"]
    assert "# the loads" in config.read_text()


def test_rename_out_of_a_glob_keeps_it_built(repo):
    config = write(repo / "p.ymprint.yml", "_build:\n  documents:\n    - docs/*.yml\n")
    write(repo / "docs" / "a.yml", "A: [x]\n")
    result = rename_file(Ymprint(), config, repo / "docs" / "a.yml", repo / "docs" / "a.yaml")
    assert result.changes == ["added `docs/a.yaml` to `_build.documents`: `docs/*.yml` built it, but doesn't match its new name"]
    rename_file(Ymprint(), config, repo / "docs" / "a.yaml", repo / "docs" / "b.yaml")
    assert list(ProjectConfig(config).data["_build"]["documents"]) == ["docs/*.yml", "docs/b.yaml"]


def test_rename_refuses_an_existing_file_and_changes_nothing(project, repo):
    add_file(Ymprint(), project, repo / "a.yml")
    write(repo / "b.yml", "B: [x]\n")
    before = config_text(project)
    with pytest.raises(ScaffoldError, match="already exists"):
        rename_file(Ymprint(), project, repo / "a.yml", repo / "b.yml")
    assert config_text(project) == before and (repo / "a.yml").exists()


def test_rename_a_folder_moves_every_entry_under_it(repo):
    config = write(repo / "p.ymprint.yml", """\
        _build:
          documents:
            - ./notes/*.yml   # the notes
            - notes/deep/report.yml
            - summary.yml
        _data:
          k_values: partials/k.yml
          frame:
            from: [notes/a.py, b.py]
          loads:
            path: notes/loads.csv
          partials_dir: notesbook/x.yml
        _render:
          notes/calc.yml: {}
        _add:
          documents:
            template: notes/template.yml
    """)
    for f in ["notes/a.yml", "notes/deep/report.yml", "notes/a.py", "notes/loads.csv", "notes/calc.yml",
              "notes/template.yml", "notesbook/x.yml", "summary.yml", "b.py", "partials/k.yml"]:
        write(repo / f, "x: 1\n")
    result = rename_folder(Ymprint(), config, repo / "notes", repo / "calcs")
    assert (repo / "calcs" / "deep" / "report.yml").exists() and not (repo / "notes").exists()
    data = ProjectConfig(config).data
    assert list(data["_build"]["documents"]) == ["./calcs/*.yml", "calcs/deep/report.yml", "summary.yml"]
    assert list(data["_data"]["frame"]["from"]) == ["calcs/a.py", "b.py"]
    assert data["_data"]["loads"]["path"] == "calcs/loads.csv"
    assert data["_data"]["partials_dir"] == "notesbook/x.yml"  # a name that only starts the same
    assert data["_data"]["k_values"] == "partials/k.yml"
    assert list(data["_render"]) == ["calcs/calc.yml"]
    assert data["_add"]["documents"]["template"] == "calcs/template.yml"
    assert "# the notes" in config.read_text()
    assert len(result.changes) == 6
    assert any("Python files" in n for n in result.notes)


def test_rename_a_nested_folder_out_of_a_glob_keeps_its_files_built(repo):
    config = write(repo / "p.ymprint.yml", "_build:\n  documents:\n    - '*/report.yml'\n")
    write(repo / "sub" / "report.yml", "A: [x]\n")
    result = rename_folder(Ymprint(), config, repo / "sub", repo / "deep" / "sub")
    assert list(ProjectConfig(config).data["_build"]["documents"]) == ["*/report.yml", "deep/sub/report.yml"]
    assert result.changes == ["added `deep/sub/report.yml` to `_build.documents`: `*/report.yml` built it, but doesn't match its new path"]


def test_rename_a_folder_refuses_a_clash_itself_and_the_root(repo):
    config = write(repo / "p.ymprint.yml", "_data:\n  k: a/k.yml\n")
    write(repo / "a" / "k.yml", "x: 1\n")
    write(repo / "b" / "keep.yml", "x: 1\n")
    before = config.read_text()
    with pytest.raises(ScaffoldError, match="already exists"):
        rename_folder(Ymprint(), config, repo / "a", repo / "b")
    with pytest.raises(ScaffoldError, match="into itself"):
        rename_folder(Ymprint(), config, repo / "a", repo / "a" / "inner")
    with pytest.raises(ScaffoldError, match="project's own folder"):
        rename_folder(Ymprint(), config, repo, repo.parent / "elsewhere")
    assert config.read_text() == before and (repo / "a" / "k.yml").exists()


def test_ymproj_rename_takes_a_folder(project, repo):
    add_file(Ymprint(), project, repo / "docs" / "report.yml")
    result = run(["rename", str(repo / "docs"), str(repo / "reports")])
    assert result.exit_code == 0, result.output
    assert "Renamed docs to reports." in result.output
    assert "reports/report.yml" in list(ProjectConfig(project).data["_build"]["documents"])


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
    monkeypatch.setattr(project_cli, "is_okular_installed", lambda: True)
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
    monkeypatch.setattr(project_cli, "is_okular_installed", lambda: True)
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


# --- fixes from the field test ---------------------------------------------------------


def test_a_data_file_needs_a_loader(project, repo):
    with pytest.raises(ScaffoldError, match="no data loader for loads.toml"):
        add_file(Ymprint(), project, repo / "loads.toml", data_name="loads", role="data")
    assert not (repo / "loads.toml").exists()


def test_an_upper_case_extension_is_refused(project, repo):
    with pytest.raises(ScaffoldError, match="lower case"):
        add_file(Ymprint(), project, repo / "Upper.YML")
    # Data loaders don't mind the case.
    add_file(Ymprint(), project, repo / "Design.YML", data_name="design", role="data")


def test_paths_are_normalised(project, repo, monkeypatch):
    monkeypatch.chdir(repo)
    result = run(["add", "sub/../tricky.yml"])
    assert result.exit_code == 0, result.output
    assert list(ProjectConfig(project).data["_build"]["documents"]) == ["tricky.yml"]
    assert "../" not in result.output
    assert run(["remove", "./other/../tricky.yml"]).exit_code == 0
    assert list(ProjectConfig(project).data["_build"]["documents"]) == []


def test_add_asks_before_starting_a_project_in_the_only_folder(home):
    # With no git repository, a folder right in home offers itself and home: two choices.
    # The home folder alone is one choice, and asks sternly.
    result = run(["add", str(home / "loose.yml")], input="n\n")
    assert result.exit_code == 1
    assert "home folder" in result.output
    assert not (home / "home.ymprint.yml").exists() and not (home / "loose.yml").exists()


def test_init_in_home_asks_first(home, monkeypatch):
    monkeypatch.chdir(home)
    assert run(["init"], input="n\n").exit_code == 1
    assert not (home / "home.ymprint.yml").exists()
    assert run(["init"], input="y\n").exit_code == 0
    assert (home / "home.ymprint.yml").exists()


def test_the_folder_choice_never_offers_the_filesystem_root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    folder = tmp_path / "a" / "b"
    folder.mkdir(parents=True)
    folders = folder_choice(folder).folders
    assert folders[0] == folder.resolve()
    assert all(len(f.parts) > 2 for f in folders)


def test_invalid_yaml_in_the_config_is_reported_with_its_file(repo, monkeypatch):
    write(repo / "p.ymprint.yml", "_data:\n  design: [unclosed\n")
    monkeypatch.chdir(repo)
    for args in (["add", "doc.yml"], ["list"], ["edit", "--no-live"], ["remove", "doc.yml"]):
        result = run(args, input="q\n")
        assert result.exit_code == 1, args
        assert "p.ymprint.yml is not valid YAML (line 3" in result.output, args
        assert "Traceback" not in result.output
    assert not (repo / "doc.yml").exists()


def test_comments_stay_above_the_key_they_belong_to(repo):
    config = write(repo / "p.ymprint.yml", """\
        _data:
          design: d.yml  # the schedule
          frame:
            from: a.py
          # Produced data ends here.
        _build:
          documents:
            - 6-documentation/*.yml
        # One calc sheet per member.
        _render:
          calc.yml: {}
    """)
    app = Ymprint()
    add_file(app, config, repo / "doc.yml")
    add_file(app, config, repo / "b.py", data_name="frame", role="from")
    add_file(app, config, repo / "c.py", data_name="caps", role="from")
    assert config.read_text() == textwrap.dedent("""\
        _data:
          design: d.yml  # the schedule
          frame:
            from:
              - a.py
              - b.py
          caps:
            from: c.py
          # Produced data ends here.
        _build:
          documents:
            - 6-documentation/*.yml
            - doc.yml
        # One calc sheet per member.
        _render:
          calc.yml: {}
    """)
    remove_file(app, config, repo / "doc.yml")
    remove_file(app, config, repo / "c.py")
    text = config.read_text()
    assert "  # Produced data ends here.\n_build:" in text
    assert "    - 6-documentation/*.yml\n# One calc sheet per member.\n_render:" in text


def test_registering_another_file_does_not_make_steps_stale(project, repo):
    app = Ymprint()
    add_file(app, project, repo / "4-design" / "design.yml", data_name="design", role="data")
    write(repo / "4-design" / "design.yml", "B01: {span: 6}\n")
    add_file(app, project, repo / "docs" / "report.yml")
    write(repo / "docs" / "report.yml", "Report:\n  - \"Span {{ design.B01.span }} m\"\n")
    assert Build(app, repo).run().count("built") == 1
    add_file(app, project, repo / "docs" / "appendix.yml")
    add_file(app, project, repo / "loads.yml", data_name="loads", role="data")
    statuses = {s.id: s.status for s in list_project(app, project).steps}
    assert statuses["docs/report.yml"] == "up-to-date"
    # A change to what it does use still counts.
    text = project.read_text().replace("design: 4-design/design.yml", "design: 4-design/design.yml\n  extra: x.yml")
    project.write_text(text.replace("_data:\n", "_style:\n  body: {size: 11}\n_data:\n"))
    assert {s.id: s.reasons for s in list_project(app, project).steps}["docs/report.yml"] == ["repo.ymprint.yml changed"]


def test_remove_delete_of_a_globbed_file_does_not_give_glob_advice(repo):
    write(repo / "p.ymprint.yml", "_build:\n  documents:\n    - docs/*.yml\n")
    write(repo / "docs" / "a.yml", "A: [x]\n")
    deleted = run(["remove", str(repo / "docs" / "a.yml"), "--delete"], input="y\n")
    assert "still built" not in deleted.output and "Deleted docs/a.yml" in deleted.output
    write(repo / "docs" / "a.yml", "A: [x]\n")
    kept = run(["remove", str(repo / "docs" / "a.yml"), "--delete"], input="n\n")
    assert "Kept the file." in kept.output and "still built" in kept.output


def test_no_build_and_the_script_note(project, repo):
    helper = run(["add", str(repo / "tools" / "helper.py"), "--no-build"])
    assert helper.exit_code == 0, helper.output
    assert "helper.py" not in project.read_text() and (repo / "tools" / "helper.py").exists()
    script = run(["add", str(repo / "calc.py")])
    assert "`ym build` will run calc.py as a step" in script.output
    assert run(["add", str(repo / "x.yml"), "--data", "x", "--no-build"]).exit_code == 2


def test_the_flow_style_note_names_only_what_changed(repo):
    config = write(repo / "p.ymprint.yml", "_data: {design: d.yml}\n_build: {documents: [a.yml]}\n")
    write(repo / "a.yml", "A: [x]\n")
    result = add_file(Ymprint(), config, repo / "b.yml")
    assert result.notes == ["`_build.documents` in p.ymprint.yml uses flow style; its layout may change."]


def test_after_add_runs_after_the_summary(project, repo):
    app = Ymprint()

    @app.after_add
    def say(event):
        print("HOOK RAN")

    result = run(["add", str(repo / "doc.yml")], app=app)
    assert result.output.index("Created") < result.output.index("HOOK RAN")


def test_two_configs_in_one_folder_are_pointed_out(repo):
    write(repo / "a.ymprint.yml", "_build:\n  documents: []\n")
    write(repo / "b.ymprint.yml", "_build:\n  documents: []\n")
    result = run(["add", str(repo / "doc.yml")])
    assert "uses a.ymprint.yml and ignores b.ymprint.yml" in result.output


def test_edit_without_okular_opens_the_editor_only(documents, repo, monkeypatch):
    import ymprint.cli.project as project_cli

    opened, live = [], []
    monkeypatch.setattr(project_cli, "is_okular_installed", lambda: False)
    monkeypatch.setattr(project_cli, "open_in_editor", lambda path: opened.append(path) or "gedit")
    monkeypatch.setattr(project_cli, "run_live", lambda app, path, console=None: live.append(path) or 0)
    monkeypatch.chdir(repo)
    result = run(["edit"], input="2\n1\n")
    assert result.exit_code == 0, result.output
    assert opened == [repo / "6-documentation" / "report.yml"] and live == []
    assert "Okular" in result.output and "--no-live" in result.output


def test_an_existing_data_file_is_registered_as_it_is(project, repo):
    loads = repo / "loads.csv"
    loads.write_text("case,w\nD,12.5\n")
    result = add_file(Ymprint(), project, loads, data_name="loads", role="data")
    assert result.existing and result.written == loads
    assert loads.read_text() == "case,w\nD,12.5\n"
    assert "loads: loads.csv" in project.read_text()


def test_an_existing_document_is_still_refused(project, repo):
    (repo / "note.yml").write_text("A:\n  - b\n")
    with pytest.raises(ScaffoldError, match="add it with --data NAME"):
        add_file(Ymprint(), project, repo / "note.yml")


def test_a_new_workbook_is_refused(project, repo):
    with pytest.raises(ScaffoldError, match="can't start an empty .xlsx file"):
        add_file(Ymprint(), project, repo / "loads.xlsx", data_name="loads", role="data")
    assert not (repo / "loads.xlsx").exists()


def test_messages_name_the_apps_own_command(project, repo):
    app = Ymprint(name="des")
    with pytest.raises(ScaffoldError, match="des add can't start an empty .xlsx"):
        add_file(app, project, repo / "x.xlsx", data_name="x", role="data")
    result = add_file(app, project, repo / "note.yml", notes=True)
    assert "`des add --data NAME`" in (repo / "note.yml").read_text()


# --- the project's own add rules (`_add`) --------------------------------------------


NOTE_TEMPLATE = """\
_vars:
  note_no: {{ new.data_name }}
  note_title: {{ new.title }}
  designer: {{ new.author }}
  date: {{ new.date }}
  name: "{{ project.name }}"
_export:
  title: $note_title
{{ new.title }}:
  - Number {{ new.n }}, file {{ new.file }}.
"""


@pytest.fixture
def ruled(project, repo, monkeypatch):
    """A project whose `_add` rules number notes DNnn, each producing its data source."""
    monkeypatch.setenv("YMPRINT_AUTHOR", "A. Engineer")
    write(repo / "_templates" / "note.yml", NOTE_TEMPLATE)
    text = project.read_text() + textwrap.dedent("""\
        _add:
          documents:
            name: "DN{n:02d}-{name}"
            data: "DN{n:02d}"
            template: _templates/note.yml
            notes: true
    """)
    project.write_text(text)
    return project


def test_add_rules_name_number_and_register_a_document(ruled, repo):
    first = add_file(Ymprint(), ruled, repo / "deck-slab.yml")
    second = add_file(Ymprint(), ruled, repo / "calcs" / "stringers.yml")
    assert first.written == repo / "DN01-deck-slab.yml"
    assert second.written == repo / "calcs" / "DN02-stringers.yml"
    data = ProjectConfig(ruled).data["_data"]
    assert data["DN01"]["from"] == "DN01-deck-slab.yml"
    assert data["DN02"]["from"] == "calcs/DN02-stringers.yml"
    text = second.written.read_text()
    assert "note_no: DN02\n  note_title: Stringers\n  designer: A. Engineer\n" in text
    assert 'name: "{{ project.name }}"' in text  # the document's own Jinja is left alone
    assert "Number 2, file DN02-stringers.yml." in text
    assert "#   DN01 <- DN01-deck-slab.yml: title" in text  # notes: true, with the exports


def test_add_rules_keep_a_name_already_in_the_projects_form(ruled, repo):
    result = add_file(Ymprint(), ruled, repo / "DN07-pier.yml")
    assert result.written == repo / "DN07-pier.yml"
    assert "DN07" in ProjectConfig(ruled).data["_data"]
    assert "note_title: Pier\n" in result.written.read_text()
    assert add_file(Ymprint(), ruled, repo / "next.yml").written == repo / "DN08-next.yml"


def test_add_rules_number_from_data_names_too(ruled, repo):
    config = ProjectConfig(ruled)
    config.register_producer("DN04", "elsewhere/old.yml")
    config.save()
    assert add_file(Ymprint(), ruled, repo / "next.yml").written == repo / "DN05-next.yml"


def test_add_rules_leave_data_and_scripts_alone(ruled, repo):
    assert add_file(Ymprint(), ruled, repo / "loads.json", data_name="loads", role="data").written == repo / "loads.json"
    assert add_file(Ymprint(), ruled, repo / "frame.py").written == repo / "frame.py"
    assert add_file(Ymprint(), ruled, repo / "out.yml", data_name="out", role="from").written == repo / "out.yml"


def test_a_partial_is_declared_by_its_file_and_skips_the_add_rules(ruled, repo):
    result = add_file(Ymprint(), ruled, repo / "lib" / "mr_calc.yml", data_name="mr_calc", role="partial")
    assert result.written == repo / "lib" / "mr_calc.yml"  # not numbered DNnn
    assert result.registered == ["`_data`: mr_calc: lib/mr_calc.yml"]
    data = ProjectConfig(ruled).data
    assert data["_data"]["mr_calc"] == "lib/mr_calc.yml"
    assert "lib/mr_calc.yml" not in (data["_build"]["documents"] or [])
    text = result.written.read_text()
    assert "_export" not in text and "note_no" not in text  # not the note template
    assert "`_include: mr_calc`" in text and "_vars: {}" in text and "\nMr calc:\n  - >" in text


def test_a_new_partial_is_included_and_listed(project, repo):
    from ymprint.partials import catalog_for, describe, partials_in

    add_file(Ymprint(), project, repo / "lib" / "check.yml", data_name="check", role="partial", notes=True)
    partial = repo / "lib" / "check.yml"
    text = partial.read_text()
    assert text.index("# Check.") < text.index("# Data sources")  # its description stays first
    assert partials_in(catalog_for(repo)) == {"check": partial.resolve()}
    assert describe(partial).about.startswith("Check.")
    write(repo / "doc.yml", "Doc:\n  - _include: check\n")
    Ymprint().render(repo / "doc.yml", repo / "doc.pdf")
    assert (repo / "doc.pdf").exists()


def test_add_partial_on_the_command_line(project, repo):
    result = run(["add", str(repo / "lib" / "span.yml"), "--partial", "span"])
    assert result.exit_code == 0, result.output
    assert "`_data`: span: lib/span.yml" in result.output
    assert run(["add", str(repo / "x.py"), "--partial", "x"]).exit_code != 0  # a partial is .yml
    both = run(["add", str(repo / "y.yml"), "--partial", "y", "--data", "y"])
    assert both.exit_code == 2 and "one of --data, --from and --partial" in both.output


def test_an_app_template_hook_wins_over_the_rules_template(ruled, repo):
    app = Ymprint()

    @app.add_template
    def own(event):
        return f"{event.vars['title']}:\n  - From the app ({event.data_name}).\n"

    result = add_file(app, ruled, repo / "deck.yml")
    assert result.written == repo / "DN01-deck.yml"
    assert "From the app (DN01)." in result.written.read_text()


def test_add_rules_mistakes_are_reported(ruled, repo):
    text = ruled.read_text()
    ruled.write_text(text.replace('name: "DN{n:02d}-{name}"', 'name: "DN{num}-{name}"'))
    with pytest.raises(ScaffoldError, match=r"uses \{num\}"):
        add_file(Ymprint(), ruled, repo / "a.yml")
    ruled.write_text(text.replace("notes: true", "notse: true"))
    with pytest.raises(ScaffoldError, match="'notse'"):
        add_file(Ymprint(), ruled, repo / "a.yml")
    ruled.write_text(text)
    write(repo / "_templates" / "note.yml", "{{ new.titel }}:\n  - x\n")
    with pytest.raises(ScaffoldError, match=r"new\.titel.*new\.title"):
        add_file(Ymprint(), ruled, repo / "a.yml")
    assert not (repo / "DN01-a.yml").exists()


def test_the_rules_template_is_not_offered_by_edit(ruled, repo):
    add_file(Ymprint(), ruled, repo / "deck.yml")
    files = eligible_files(Ymprint(), ruled).files
    assert repo / "DN01-deck.yml" in files
    assert (repo / "_templates" / "note.yml").resolve() not in files


def test_changing_the_add_rules_does_not_rebuild_anything(ruled, repo):
    from ymprint.build import config_digest

    before = config_digest(ruled, [], repo / "x.yml")
    ruled.write_text(ruled.read_text().replace("notes: true", "notes: false"))
    assert config_digest(ruled, [], repo / "x.yml") == before


def test_plain_ymproj_add_follows_the_rules(ruled, repo):
    result = run(["add", str(repo / "deck.yml")])
    assert result.exit_code == 0, result.output
    assert (repo / "DN01-deck.yml").exists()
    assert "DN01: from: DN01-deck.yml" in result.output


# --- project templates -----------------------------------------------------------------


@pytest.fixture
def template(tmp_path):
    template = tmp_path / "template"
    write(template / "config.yml", """\
        # The house style.
        _style:
          body:
            size: 9.5
        _add:
          documents:
            name: "N{n}-{name}"
            data: "N{n}"
            template: _house/note.yml
        _data:
          project: project.yml
    """)
    write(template / "project.yml", "name: {{ init.project }}\nstarted: {{ init.date }}\n")
    write(template / "_house" / "note.yml", "_vars:\n  title: {{ new.title }}\n{{ new.title }}:\n  - Text.\n")
    (template / "_house" / "sheet.pdf").write_bytes(b"%PDF-1.4 not really\n")
    (template / "__pycache__").mkdir()
    (template / "__pycache__" / "x.pyc").write_bytes(b"")
    return template


def test_a_project_template_starts_the_config_and_copies_its_files(template, home):
    from ymprint.scaffold import start_project

    folder = home / "riverside-footbridge"
    result = start_project(folder, template=template)
    text = result.config.read_text()
    assert text.startswith("# The ymprint project config for riverside-footbridge.")
    assert "# The house style.\n_style:" in text
    assert "_build:\n  documents: []" in text
    assert sorted(result.copied) == ["_house/note.yml", "_house/sheet.pdf", "project.yml"]
    assert (folder / "project.yml").read_text().startswith("name: Riverside Footbridge\nstarted: 20")
    assert (folder / "_house" / "note.yml").read_text() == (template / "_house" / "note.yml").read_text()
    assert (folder / "_house" / "sheet.pdf").read_bytes() == b"%PDF-1.4 not really\n"
    assert not (folder / "config.yml").exists() and not (folder / "__pycache__").exists()
    assert ProjectConfig(result.config).data["_data"]["project"] == "project.yml"


def test_a_project_template_never_replaces_a_file(template, home):
    from ymprint.scaffold import start_project

    folder = home / "bridge"
    write(folder / "project.yml", "name: Mine\n")
    result = start_project(folder, template=template)
    assert result.kept == ["project.yml"]
    assert (folder / "project.yml").read_text() == "name: Mine\n"


def test_a_project_template_without_config_yml_writes_nothing(tmp_path, home):
    from ymprint.scaffold import start_project

    (tmp_path / "empty-template").mkdir()
    with pytest.raises(ScaffoldError, match="has no config.yml"):
        start_project(home / "bridge", template=tmp_path / "empty-template")
    assert not (home / "bridge").exists()


def test_the_first_add_of_an_app_with_a_project_template_starts_from_it(template, home, monkeypatch):
    monkeypatch.setenv("YMPRINT_AUTHOR", "A. Engineer")
    folder = home / "notes" / "riverside"
    folder.mkdir(parents=True)
    app = Ymprint(name="des", project_template=template)
    result = run(["add", str(folder / "deck.yml")], input="\n", app=app)
    assert result.exit_code == 0, result.output
    assert "From the project template: _house/note.yml, _house/sheet.pdf, project.yml." in result.output
    assert body(folder / "N1-deck.yml") == "_vars:\n  title: Deck\nDeck:\n  - Text.\n"


def test_ymproj_init_takes_a_project_template(template, repo):
    result = run(["init", str(repo / "bridge"), "--template", str(template)], input="n\n")
    assert result.exit_code == 0, result.output
    assert (repo / "bridge" / "_house" / "note.yml").exists()


# --- an app's project commands --------------------------------------------------------


def test_an_apps_project_cli_has_the_render_commands(recwarn):
    names = {c.name for c in Ymprint(name="des").project_cli().registered_commands}
    assert {"init", "add", "list", "remove", "edit", "convert", "live", "build", "graph"} <= names
    assert "build" not in {c.name for c in Ymprint().project_cli().registered_commands}
    assert not [w for w in recwarn if "renders differently" in str(w.message)]


def test_an_app_that_renders_differently_is_warned_about(tmp_path):
    app = Ymprint(name="des", config_path=tmp_path)

    @app.before_render
    def fill(event):
        pass

    @app.block("_stamp")
    def stamp(key, value, context):
        return []

    assert app.render_differences() == [
        f"its own config ({tmp_path})", "render hooks (before_render)", "blocks of its own (_stamp)",
    ]
    with pytest.warns(UserWarning, match="won't build the same with `ym build`"):
        app.project_cli()


# --- the editor schema ---------------------------------------------------------------------------


def test_add_points_a_new_document_at_the_projects_schema(project, repo):
    result = add_file(Ymprint(), project, repo / "reports" / "beam.yml")
    schema = repo / "ym.schema.json"
    assert result.schema == schema
    assert (repo / "reports" / "beam.yml").read_text().startswith("# yaml-language-server: $schema=../ym.schema.json\n")
    assert "_table" in json.loads(schema.read_text())["propertyNames"]["then"]["pattern"]


def test_add_points_only_yaml_documents_at_the_schema(project, repo):
    add_file(Ymprint(), project, repo / "calc.py")
    add_file(Ymprint(), project, repo / "loads.yml", data_name="loads", role="data")
    assert "yaml-language-server" not in (repo / "calc.py").read_text()
    assert "yaml-language-server" not in (repo / "loads.yml").read_text()


def test_add_keeps_a_templates_own_schema_line(project, repo):
    app = Ymprint(starter_document="# yaml-language-server: $schema=elsewhere.json\n{title}: []\n")
    add_file(app, project, repo / "doc.yml")
    assert (repo / "doc.yml").read_text().count("yaml-language-server") == 1
    assert not (repo / "ym.schema.json").exists()


def test_add_no_schema(project, repo):
    result = run(["add", "--no-schema", str(repo / "doc.yml")])
    assert result.exit_code == 0, result.output
    assert "yaml-language-server" not in (repo / "doc.yml").read_text()
    assert not (repo / "ym.schema.json").exists()


def test_add_says_where_the_schema_is(project, repo):
    result = run(["add", str(repo / "doc.yml")])
    assert "Editors check it against repo/ym.schema.json." in result.output


def test_add_still_writes_the_document_when_the_schema_fails(project, repo, monkeypatch):
    monkeypatch.setattr("ymprint.schema.document_schema", lambda app: 1 / 0)
    result = add_file(Ymprint(), project, repo / "doc.yml")
    assert result.schema is None
    assert "yaml-language-server" not in (repo / "doc.yml").read_text()
    assert any(n.startswith("No editor schema: writing ym.schema.json failed") for n in result.notes)


def test_build_refreshes_a_schema_the_project_has(project, repo):
    schema = repo / "ym.schema.json"
    run_build = lambda: CliRunner().invoke(Ymprint().cli(), ["build", "--project", str(repo)], terminal_width=200)
    result = run_build()
    assert not schema.exists(), result.output  # a project without one doesn't get one
    schema.write_text("{}\n")
    result = run_build()
    assert "Updated ym.schema.json to match the installed blocks." in result.output
    assert json.loads(schema.read_text())["$schema"].endswith("2020-12/schema")
    assert "ym.schema.json" not in run_build().output  # unchanged: not rewritten


# --- schema: pointing existing documents at the project's schema -----------------------


@pytest.fixture
def old_project(project, repo):
    """A project from before `add` wrote schema lines: documents, a partial, data."""
    app = Ymprint()
    write(repo / "calcs" / "beam.yml", "Beam:\n  - A beam.\n")
    write(repo / "calcs" / "crlf.yml", "Column:\r\n  - A column.\r\n")
    (repo / "calcs" / "bom.yml").write_bytes(b"\xef\xbb\xbfSlab:\n  - A slab.\n")
    write(repo / "notes" / "draft.yml", "Draft:\n  - Not in the build.\n")
    write(repo / "lib" / "rect.yml", "_vars:\n  b: 50  # mm\nSection:\n  - _hc: S = b\n")
    write(repo / "lib" / "sections.yml", "W310x39:\n  Zx: 1\n")
    write(repo / "nested" / "n.ymprint.yml", "")
    write(repo / "nested" / "inner.yml", "Inner:\n  - x\n")
    write(repo / ".venv" / "lib.yml", "Lib:\n  - x\n")
    project.write_text(project.read_text().replace(
        "_data:\n", "_data:\n  rect: lib/rect.yml\n  sections: lib/sections.yml\n"
    ).replace("documents: []", "documents:\n    - calcs/*.yml"))
    add_file(app, project, repo / "calcs" / "new.yml")  # has a schema line already
    return app


def test_schema_plan_finds_the_documents_without_a_schema_line(old_project, project, repo):
    plan = plan_schema(old_project, project)
    rel = lambda paths: [p.relative_to(repo).as_posix() for p in paths]
    assert plan.schema == repo / "ym.schema.json"
    assert rel(plan.missing) == ["calcs/beam.yml", "calcs/bom.yml", "calcs/crlf.yml", "lib/rect.yml", "notes/draft.yml"]
    assert rel(plan.pointed) == ["calcs/new.yml"]


def test_applying_it_points_each_document_and_keeps_its_bytes(old_project, project, repo):
    beam = (repo / "calcs" / "beam.yml").read_text()
    apply_schema(old_project, plan_schema(old_project, project))
    assert (repo / "ym.schema.json").is_file()
    assert (repo / "calcs" / "beam.yml").read_text() == "# yaml-language-server: $schema=../ym.schema.json\n" + beam
    assert (repo / "calcs" / "crlf.yml").read_bytes() == b"# yaml-language-server: $schema=../ym.schema.json\r\nColumn:\r\n  - A column.\r\n"
    assert (repo / "calcs" / "bom.yml").read_bytes().startswith(b"\xef\xbb\xbf# yaml-language-server: $schema=../ym.schema.json\nSlab:")
    assert (repo / "lib" / "sections.yml").read_text() == "W310x39:\n  Zx: 1\n"
    assert not (repo / "nested" / "inner.yml").read_text().startswith("#")
    assert plan_schema(old_project, project).missing == []


def test_the_partial_keeps_its_description_and_still_renders(old_project, project, repo):
    from ymprint.partials import describe

    (repo / "lib" / "rect.yml").write_text("# Section modulus of a rectangle.\n" + (repo / "lib" / "rect.yml").read_text())
    apply_schema(old_project, plan_schema(old_project, project))
    info = describe(repo / "lib" / "rect.yml")
    assert info.about == "Section modulus of a rectangle."
    assert [p.name for p in info.params] == ["b"]


def test_ymproj_schema_asks_then_points_them(old_project, project, repo, monkeypatch):
    monkeypatch.chdir(repo / "calcs")
    dry = run(["schema", "--dry-run"], app=old_project)
    assert dry.exit_code == 0, dry.output
    assert "calcs/beam.yml" in dry.output and "ym.schema.json (refresh)" in dry.output
    assert "1 document already names a schema, and stays as it is." in dry.output
    assert run(["schema"], input="n\n", app=old_project).exit_code == 1
    assert not (repo / "calcs" / "beam.yml").read_text().startswith("#")
    result = run(["schema"], input="y\n", app=old_project)
    assert result.exit_code == 0, result.output
    assert "5 documents pointed at it" in result.output
    assert (repo / "calcs" / "beam.yml").read_text().startswith("# yaml-language-server:")
    again = run(["schema", "--yes"], app=old_project)
    assert "Every document already names a schema." in again.output


def test_with_the_render_commands_it_is_project_schema():
    names = [c.name for c in Ymprint().project_cli(render_commands=True).registered_commands]
    assert "project-schema" in names and names.count("schema") == 1
