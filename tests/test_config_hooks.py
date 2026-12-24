"""Hooks named in the project config (`_hooks`), from the `ymprint.hooks` entry-point group."""
import io
import json
import sys
from importlib.metadata import EntryPoint

import pymupdf as mu
import pytest

from ymprint import Ymprint, plugins
from ymprint.build import Build
from ymprint.cli.daemon import Daemon
from ymprint.config_hooks import ConfigHookError
from ymprint.exceptions import YMPrintSyntaxException
from ymprint.render import RenderCallbackError
from ymprint.scaffold import add_file

MODULE = '''
CALLS = []

def city(event):
    CALLS.append("city")
    event.vars["city"] = "Vancouver"

def shout(event, context):
    CALLS.append("shout")
    context["vars"]["city"] = context["vars"]["city"].upper()

def done(event):
    CALLS.append("done")
    assert event.pdf.exists()

def fail(event):
    raise KeyError("boom")

def drop_configs(event):
    event.config_paths = ()

def record(event):
    """Writes a file it also declares as an input, as a carried-over record would be."""
    path = event.base_dir / "record.txt"
    path.write_text("same every time")
    event.inputs.add(path)

def dated(event):
    event.path = event.path.parent / event.path.stem / f"2026-12-24_{event.path.name}"
    event.vars["city"] = "Vancouver"

def template(event):
    return f"Report:\\n  - Visit to {event.vars['city']}\\n"

def beside(event):
    event.path.with_suffix(".txt").write_text(event.text)

not_callable = 42
'''


@pytest.fixture
def hooks(tmp_path, monkeypatch):
    """Fakes an installed package with the hooks above, and returns its module's calls."""
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "fake_hooks.py").write_text(MODULE)
    monkeypatch.syspath_prepend(str(lib))
    monkeypatch.delitem(sys.modules, "fake_hooks", raising=False)
    names = ["city", "shout", "done", "fail", "drop_configs", "record", "dated", "template", "beside", "not_callable"]
    eps = [EntryPoint(f"site.{n}", f"fake_hooks:{n}", plugins.HOOKS_ENTRY_POINT_GROUP) for n in names]
    eps.append(EntryPoint("site.gone", "no_such_module:hook", plugins.HOOKS_ENTRY_POINT_GROUP))
    monkeypatch.setattr(plugins, "entry_points", lambda group: eps if group == plugins.HOOKS_ENTRY_POINT_GROUP else [])
    monkeypatch.setattr(plugins, "_hooks", None)
    monkeypatch.setattr(plugins, "_plugin_blocks", None)
    import fake_hooks

    return fake_hooks.CALLS


@pytest.fixture
def project(tmp_path):
    """Returns make(config): a project folder with a one-line document, report.yml."""
    root = tmp_path / "job"
    root.mkdir()
    (root / "report.yml").write_text("Report:\n  - In {{ city }}\n_vars: {city: nowhere}\n")

    def make(config: str):
        (root / "job.ymprint.yml").write_text(config)
        return root

    return make


def text_of(pdf) -> str:
    with mu.open(pdf) as doc:
        return "".join(page.get_text() for page in doc)


def test_render_hooks_run_at_their_stages(hooks, project):
    root = project("_hooks:\n  before_render: site.city\n  on_context: [site.shout]\n  after_render: [site.done]\n")
    event = Ymprint().render(root / "report.yml")
    assert "In VANCOUVER" in text_of(event.pdf)
    assert hooks == ["city", "shout", "done"]


def test_an_installed_hook_does_nothing_until_a_config_names_it(hooks, project):
    event = Ymprint().render(project("_build: {documents: []}\n") / "report.yml")
    assert "In nowhere" in text_of(event.pdf)
    assert hooks == []


def test_the_apps_hooks_run_first_and_are_left_as_they_were(hooks, project):
    app = Ymprint()
    app.before_render(lambda event: hooks.append("app"))
    root = project("_hooks: {before_render: [site.city]}\n")
    app.render(root / "report.yml")
    app.render(root / "report.yml")
    assert hooks == ["app", "city", "app", "city"]
    assert len(app.hooks.before_render) == 1


def test_layers_add_up_and_a_hook_named_twice_runs_once(hooks, project, tmp_path):
    house = tmp_path / "house.ymprint.yml"
    house.write_text("_hooks: {before_render: [site.city], after_render: [site.done]}\n")
    root = project("_hooks: {before_render: [site.city, site.city]}\n")
    Ymprint(config_path=house).render(root / "report.yml")
    assert hooks == ["city", "done"]


def test_a_hook_that_changes_the_configs_does_not_change_which_hooks_run(hooks, project):
    root = project("_hooks: {before_render: [site.drop_configs, site.city], after_render: [site.done]}\n")
    Ymprint().render(root / "report.yml")
    assert hooks == ["city", "done"]


def test_the_nearest_config_decides(hooks, project):
    root = project("_hooks: {before_render: [site.city]}\n")
    nested = root / "analysis"
    nested.mkdir()
    (nested / "analysis.ymprint.yml").write_text("_build: {documents: []}\n")
    (nested / "note.yml").write_text("Note:\n  - Text\n")
    Ymprint().render(nested / "note.yml")
    assert hooks == []


@pytest.mark.parametrize("config, message", [
    ("_hooks: {before_render: [site.citty]}", "Did you mean 'site.city'"),
    ("_hooks: {before_render: [site.gone]}", "failed to load (ModuleNotFoundError"),
    ("_hooks: {before_render: [site.not_callable]}", "is not callable"),
    ("_hooks: {before_rendr: [site.city]}", "the stages are before_render"),
    ("_hooks: [site.city]", "must be a mapping of stages"),
    ("_hooks: {before_render: {a: 1}}", "must be a hook's name"),
])
def test_a_wrong_setting_is_an_authoring_error(hooks, project, config, message):
    with pytest.raises(ConfigHookError) as caught:
        Ymprint().render(project(config) / "report.yml")
    assert message in str(caught.value)
    assert "job.ymprint.yml" in str(caught.value)


def test_a_failing_render_hook_is_reported_like_an_apps(hooks, project):
    with pytest.raises(RenderCallbackError, match="KeyError"):
        Ymprint().render(project("_hooks: {before_render: [site.fail]}") / "report.yml")


def test_hooks_in_a_document_are_an_error(hooks, project):
    root = project("_build: {documents: []}\n")
    (root / "report.yml").write_text("Report:\n  - Text\n_hooks: {before_render: [site.city]}\n")
    with pytest.raises(YMPrintSyntaxException, match="belongs in the project config"):
        Ymprint().render(root / "report.yml")


ADD_CONFIG = "_hooks:\n  before_add: [site.dated]\n  add_template: [site.template]\n  after_add: [site.beside]\n"


def test_add_hooks_name_fill_in_and_follow_up(hooks, project):
    root = project(ADD_CONFIG)
    result = add_file(Ymprint(), root / "job.ymprint.yml", root / "visit.yml", schema=False)
    assert result.written == root / "visit" / "2026-12-24_visit.yml"
    assert "Visit to Vancouver" in result.written.read_text()
    assert result.written.with_suffix(".txt").read_text() == result.event.text
    assert "visit/2026-12-24_visit.yml" in (root / "job.ymprint.yml").read_text()


def test_the_daemon_reports_a_failing_add_hook_and_carries_on(hooks, project):
    root = project("_hooks: {before_add: [site.fail]}\n")
    out = io.StringIO()
    daemon = Daemon(Ymprint(), out, watch=False)
    assert daemon.handle(json.dumps({"id": 1, "cmd": "add", "path": str(root / "visit.yml")}))
    assert daemon.handle(json.dumps({"id": 2, "cmd": "ping"}))
    error, pong = [json.loads(line) for line in out.getvalue().splitlines()[-2:]]
    assert error["event"] == "error" and "'site.fail' raised KeyError" in error["message"]
    assert pong["event"] == "pong"
    assert not (root / "visit.yml").exists()


def statuses(root) -> list[str]:
    return [r.status for r in Build(Ymprint(), root).run().results]


def test_a_build_runs_the_hooks_and_follows_their_settings(hooks, project):
    config = "_build: {documents: [report.yml]}\n_hooks: {before_render: [site.city]}\n"
    root = project(config)
    assert statuses(root) == ["built"]
    assert "In Vancouver" in text_of(root / "report.pdf")
    assert statuses(root) == ["up-to-date"]
    # An add hook doesn't change what a render makes; a render hook does.
    project(config.replace("_hooks: {", "_hooks: {before_add: [site.dated], "))
    assert statuses(root) == ["up-to-date"]
    project(config.replace("[site.city]", "[site.city, site.record]"))
    assert statuses(root) == ["built"]


def test_a_hook_that_writes_what_it_reads_does_not_leave_its_document_stale(hooks, project):
    root = project("_build: {documents: [report.yml]}\n_hooks: {before_render: [site.record]}\n")
    assert statuses(root) == ["built"]
    assert statuses(root) == ["up-to-date"]
    (root / "record.txt").write_text("edited")
    assert statuses(root) == ["built"]


def test_listing_a_project_does_not_run_hooks(hooks, project):
    root = project("_build: {documents: [report.yml]}\n_hooks: {before_render: [site.city]}\n")
    assert [r.status for r in Build(Ymprint(), root, dry_run=True).run().results] == ["planned"]
    assert hooks == []
