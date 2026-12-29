"""Tests for `ym daemon`, live mode for editors spoken in JSON lines."""
import io
import json
from pathlib import Path
import os

from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.app import STARTER_DOCUMENT
from ymprint.cli.daemon import Daemon, run_daemon


def write_doc(tmp_path, name="note.yml", text=None):
    src = tmp_path / name
    src.write_text(text if text is not None else STARTER_DOCUMENT.format(title="Note"))
    return src


def converse(app, *requests, **kwargs):
    stdin = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    stdout = io.StringIO()
    code = run_daemon(app, stdin=stdin, stdout=stdout, watch=False, **kwargs)
    return code, [json.loads(line) for line in stdout.getvalue().splitlines()]


def bump_mtime(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))


def test_renders_on_request_and_ends_with_stdin(tmp_path):
    src = write_doc(tmp_path)
    code, events = converse(Ymprint(), {"id": 7, "cmd": "render", "source": str(src)})
    assert code == 0
    assert [e["event"] for e in events] == ["ready", "rendering", "rendered", "bye"]
    assert events[0]["protocol"] == 1 and events[0]["app"] == "ym"
    done = events[2]
    assert done["id"] == 7 and done["ok"] is True
    assert done["pdf"] == str(src.with_suffix(".pdf").resolve())
    assert src.with_suffix(".pdf").read_bytes().startswith(b"%PDF")
    assert isinstance(done["ms"], int) and done["trigger"] is None


def test_keeps_one_session_per_document(tmp_path):
    src = write_doc(tmp_path)
    renders = []
    app = Ymprint()
    app.before_render(lambda e: renders.append(e.destination))
    request = {"cmd": "render", "source": str(src)}
    stdout = io.StringIO()
    daemon = Daemon(app, stdout, watch=False)
    daemon.handle(json.dumps(request))
    first = daemon.sessions[src.resolve()][1]
    daemon.handle(json.dumps(request))
    assert daemon.sessions[src.resolve()][1] is first
    # Other options make a new session.
    daemon.handle(json.dumps({**request, "dest": str(tmp_path / "other.pdf")}))
    assert daemon.sessions[src.resolve()][1] is not first
    assert renders == [src.with_suffix(".pdf"), src.with_suffix(".pdf"), tmp_path / "other.pdf"]


def test_reports_authoring_errors_as_json(tmp_path):
    src = write_doc(tmp_path, text="Title:\n  - _p: {}\n")
    _, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src)})
    done = next(e for e in events if e["event"] == "rendered")
    assert done["ok"] is False
    error = done["error"]
    assert error["kind"] == "authoring" and error["type"] == "BlockError"
    assert error["block"] == "_p"
    assert "render again" in error["text"]


def test_reports_yaml_errors_with_their_line(tmp_path):
    src = write_doc(tmp_path, text="Title:\n  - a\n   b: [\n")
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(src)})
    error = next(e for e in events if e["event"] == "rendered")["error"]
    assert error["type"] == "YamlSyntaxError" and error["line"] >= 2


def test_bad_requests_get_an_error_and_the_daemon_goes_on(tmp_path):
    src = write_doc(tmp_path)
    _, events = converse(
        Ymprint(),
        {"id": 1, "cmd": "render"},
        {"id": 2, "cmd": "render", "source": str(tmp_path / "missing.yml")},
        {"id": 3, "cmd": "explode"},
        {"id": 4, "cmd": "ping"},
        {"id": 5, "cmd": "render", "source": str(src)},
    )
    errors = {e["id"]: e["message"] for e in events if e["event"] == "error"}
    assert set(errors) == {1, 2, 3}
    assert "missing.yml" in errors[2]
    assert {"event": "pong", "id": 4} in events
    assert any(e["event"] == "rendered" and e.get("id") == 5 and e["ok"] for e in events)


def test_not_json_is_an_error_not_a_crash(tmp_path):
    stdout = io.StringIO()
    run_daemon(Ymprint(), stdin=io.StringIO("hello\n\n"), stdout=stdout, watch=False)
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [e["event"] for e in events] == ["ready", "error", "bye"]


def test_quit_stops_before_later_requests(tmp_path):
    src = write_doc(tmp_path)
    _, events = converse(Ymprint(), {"cmd": "quit"}, {"cmd": "render", "source": str(src)})
    assert [e["event"] for e in events] == ["ready", "bye"]


def test_prints_during_a_render_stay_off_the_protocol(tmp_path, capsys):
    src = write_doc(tmp_path)
    app = Ymprint()
    app.before_render(lambda e: print("hello from a hook"))
    _, events = converse(app, {"cmd": "render", "source": str(src)})
    assert all("event" in e for e in events)
    assert "hello from a hook" in capsys.readouterr().err


def test_watching_rerenders_when_a_read_file_changes(tmp_path):
    data = tmp_path / "values.yml"
    data.write_text("a: 1\n")
    src = write_doc(tmp_path, text="_data:\n  values: values.yml\nDoc:\n  - '{{ values.a }}'\n")
    stdout = io.StringIO()
    daemon = Daemon(Ymprint(), stdout, watch=True)
    daemon.handle(json.dumps({"id": 1, "cmd": "render", "source": str(src)}))
    bump_mtime(data)
    daemon.poll()  # sees the change, waits for it to settle
    daemon.poll()
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    rendered = [e for e in events if e["event"] == "rendered"]
    assert len(rendered) == 2
    assert "id" not in rendered[1] and rendered[1]["trigger"] == str(data)
    assert str(data.resolve()) in rendered[0]["inputs"]


def test_forget_ends_a_session(tmp_path):
    src = write_doc(tmp_path)
    stdout = io.StringIO()
    daemon = Daemon(Ymprint(), stdout, watch=False)
    daemon.handle(json.dumps({"cmd": "render", "source": str(src)}))
    daemon.handle(json.dumps({"id": 2, "cmd": "forget", "source": str(src)}))
    assert daemon.sessions == {}
    assert json.loads(stdout.getvalue().splitlines()[-1]) == {"event": "forgotten", "id": 2}


def test_cli_renders_src_first(tmp_path):
    src = write_doc(tmp_path)
    result = CliRunner().invoke(Ymprint().cli(), ["daemon", str(src), "--no-watch"], input="")
    assert result.exit_code == 0, result.output
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert [e["event"] for e in events] == ["ready", "rendering", "rendered", "bye"]
    assert events[2]["ok"] is True


def test_app_cli_has_the_daemon(tmp_path):
    app = Ymprint(name="des")
    result = CliRunner().invoke(app.cli(), ["daemon", "--help"])
    assert result.exit_code == 0 and "JSON" in result.output


# ---- unsaved text, block positions, projects --------------------------------

def daemon_for(app=None, watch=False):
    stdout = io.StringIO()
    return Daemon(app or Ymprint(), stdout, watch=watch), stdout


def messages(stdout):
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


def test_ready_lists_the_features():
    _, events = converse(Ymprint())
    assert {"text", "block_occurrence", "project", "add", "build"} <= set(events[0]["features"])


def test_renders_unsaved_text_as_if_it_were_the_file(tmp_path):
    (tmp_path / "values.yml").write_text("a: 41\n")
    src = write_doc(tmp_path, text="Saved:\n  - on disk\n")
    seen = []
    app = Ymprint()
    app.before_render(lambda e: seen.append(e.source))
    text = "_data:\n  values: values.yml\nUnsaved:\n  - '{{ values.a + 1 }}'\n"
    _, events = converse(app, {"cmd": "render", "source": str(src), "text": text})
    done = next(e for e in events if e["event"] == "rendered")
    assert done["ok"], done
    assert seen == [src.resolve()]
    # The file on disk is untouched; the PDF has the unsaved text, its data read relative to the file.
    assert src.read_text() == "Saved:\n  - on disk\n"
    import pymupdf
    page_text = pymupdf.open(done["pdf"])[0].get_text()
    assert "Unsaved" in page_text and "42" in page_text and "Saved" not in page_text.replace("Unsaved", "")


def test_unsaved_text_errors_name_the_file(tmp_path):
    src = write_doc(tmp_path)
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(src), "text": "Title:\n  - a\n   b: [\n"})
    error = next(e for e in events if e["event"] == "rendered")["error"]
    assert error["type"] == "YamlSyntaxError" and error["file"] == str(src)
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(src), "text": ""})
    assert "empty" in next(e for e in events if e["event"] == "rendered")["error"]["message"]


def test_a_block_error_says_which_block_with_that_key(tmp_path):
    text = "Title:\n  - _p: {content: first}\n  - _p: {content: second}\n  - _p: {}\n"
    src = write_doc(tmp_path, text=text)
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(src)})
    error = next(e for e in events if e["event"] == "rendered")["error"]
    assert (error["block"], error["occurrence"]) == ("_p", 3)
    assert "include_chain" not in error


def test_a_block_error_in_a_partial_says_so(tmp_path):
    (tmp_path / "part.yml").write_text("Part:\n  - _p: {}\n")
    src = write_doc(tmp_path, text=f"Title:\n  - _p: {{content: main}}\n  - _include: {tmp_path / 'part.yml'}\n")
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(src)})
    error = next(e for e in events if e["event"] == "rendered")["error"]
    # Counted within the partial: its first _p.
    assert (error["block"], error["occurrence"]) == ("_p", 1)
    assert error["include_chain"][-1].endswith("part.yml")


def make_project(tmp_path):
    from ymprint.scaffold import init_project

    root = tmp_path / "proj"
    root.mkdir()
    config = init_project(root)
    return root, config


def test_project_lists_documents_with_their_status(tmp_path):
    root, config = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"id": 1, "cmd": "add", "path": str(root / "docs" / "calc.yml")}))
    added = messages(out)[-1]
    assert added["event"] == "added" and added["id"] == 1
    assert added["path"] == str((root / "docs" / "calc.yml").resolve())
    assert (root / "docs" / "calc.yml").exists()
    daemon.handle(json.dumps({"id": 2, "cmd": "project", "path": str(root / "docs" / "calc.yml")}))
    project = messages(out)[-1]
    assert project["event"] == "project" and project["root"] == str(root.resolve())
    assert project["config"] == str(config.resolve())
    steps = {s["id"]: s for s in project["steps"]}
    assert steps["docs/calc.yml"]["kind"] == "document"
    assert steps["docs/calc.yml"]["path"] == str((root / "docs" / "calc.yml").resolve())


def test_add_a_partial(tmp_path):
    from ymprint.scaffold import ProjectConfig

    root, config = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"id": 1, "cmd": "add", "path": str(root / "lib" / "mr-calc.yml"), "partial": True}))
    added = messages(out)[-1]
    assert added["event"] == "added" and added["registered"] == ["`_data`: mr_calc: lib/mr-calc.yml"]
    daemon.handle(json.dumps({"id": 2, "cmd": "add", "path": str(root / "lib" / "b.yml"), "partial": "beam"}))
    assert messages(out)[-1]["registered"] == ["`_data`: beam: lib/b.yml"]
    data = ProjectConfig(config).data
    assert dict(data["_data"]) == {"mr_calc": "lib/mr-calc.yml", "beam": "lib/b.yml"}
    assert list(data["_build"]["documents"]) == []
    daemon.handle(json.dumps({"id": 3, "cmd": "add", "path": str(root / "c.yml"), "partial": 3}))
    assert messages(out)[-1]["event"] == "error"


def test_add_a_data_file(tmp_path):
    from ymprint.scaffold import ProjectConfig

    root, config = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"id": 1, "cmd": "add", "path": str(root / "data" / "floor-loads.yml"), "data": True}))
    added = messages(out)[-1]
    assert added["event"] == "added" and added["registered"] == ["`_data`: floor_loads: data/floor-loads.yml"]
    assert (root / "data" / "floor-loads.yml").is_file()
    daemon.handle(json.dumps({"id": 2, "cmd": "add", "path": str(root / "reference" / "s.yml"), "data": "lumber"}))
    assert messages(out)[-1]["registered"] == ["`_data`: lumber: reference/s.yml"]
    data = ProjectConfig(config).data
    assert dict(data["_data"]) == {"floor_loads": "data/floor-loads.yml", "lumber": "reference/s.yml"}
    assert list(data["_build"]["documents"]) == []
    daemon.handle(json.dumps({"id": 3, "cmd": "add", "path": str(root / "d.yml"), "data": True, "partial": True}))
    assert messages(out)[-1]["event"] == "error"


def test_project_outside_any_project(tmp_path):
    daemon, out = daemon_for()
    lonely = tmp_path / "lonely"
    lonely.mkdir()
    daemon.handle(json.dumps({"id": 1, "cmd": "project", "path": str(lonely)}))
    assert messages(out)[-1] == {"event": "project", "id": 1, "root": None}
    daemon.handle(json.dumps({"id": 2, "cmd": "add", "path": str(lonely / "x.yml")}))
    assert messages(out)[-1]["event"] == "error"


def test_remove_and_rename_update_the_project_config(tmp_path):
    from ymprint.scaffold import ProjectConfig

    root, config = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"cmd": "add", "path": str(root / "a.yml")}))
    daemon.handle(json.dumps({"cmd": "add", "path": str(root / "b.yml")}))
    daemon.handle(json.dumps({"id": 3, "cmd": "rename", "path": str(root / "a.yml"), "to": "c.yml"}))
    renamed = messages(out)[-1]
    assert renamed["event"] == "renamed" and renamed["id"] == 3
    assert (renamed["old"], renamed["new"], renamed["path"]) == ("a.yml", "c.yml", str(root / "c.yml"))
    assert (root / "c.yml").exists() and not (root / "a.yml").exists()
    daemon.handle(json.dumps({"id": 4, "cmd": "remove", "path": str(root / "b.yml")}))
    removed = messages(out)[-1]
    assert removed["event"] == "removed" and removed["changes"] == ["removed `b.yml` from `_build.documents`"]
    assert removed["deleted"] is False and (root / "b.yml").exists()
    daemon.handle(json.dumps({"id": 5, "cmd": "remove", "path": str(root / "c.yml"), "delete": True}))
    assert messages(out)[-1]["deleted"] is True and not (root / "c.yml").exists()
    assert list(ProjectConfig(config).data["_build"]["documents"]) == []


def test_rename_takes_a_folder(tmp_path):
    from ymprint.scaffold import ProjectConfig

    root, config = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"cmd": "add", "path": str(root / "notes" / "a.yml")}))
    daemon.handle(json.dumps({"id": 2, "cmd": "rename", "path": str(root / "notes"), "to": str(root / "calcs")}))
    renamed = messages(out)[-1]
    assert renamed["event"] == "renamed" and (renamed["old"], renamed["new"]) == ("notes", "calcs")
    assert renamed["changes"] == ["`_build.documents`: `notes/a.yml` is now `calcs/a.yml`"]
    assert (root / "calcs" / "a.yml").exists()
    assert list(ProjectConfig(config).data["_build"]["documents"]) == ["calcs/a.yml"]


def test_build_reports_each_step(tmp_path):
    root, _ = make_project(tmp_path)
    daemon, out = daemon_for()
    daemon.handle(json.dumps({"cmd": "add", "path": str(root / "a.yml")}))
    daemon.handle(json.dumps({"cmd": "add", "path": str(root / "b.yml")}))
    (root / "b.yml").write_text("Broken:\n  - _p: {}\n")
    daemon.handle(json.dumps({"id": 9, "cmd": "build", "path": str(root)}))
    events = messages(out)
    steps = [e for e in events if e["event"] == "step"]
    built = events[-1]
    assert built["event"] == "built" and built["id"] == 9
    assert {s["step"]: s["status"] for s in steps} == {"a.yml": "built", "b.yml": "failed"}
    assert next(s for s in steps if s["step"] == "b.yml")["error"]["block"] == "_p"
    assert built["ok"] is False and built["counts"]["built"] == 1 and built["counts"]["failed"] == 1
    # A second build has nothing new to do for a.yml.
    daemon.handle(json.dumps({"id": 10, "cmd": "build", "path": str(root)}))
    again = [e for e in messages(out) if e["event"] == "step" and e["id"] == 10]
    assert {s["step"]: s["status"] for s in again}["a.yml"] == "up-to-date"


def test_without_watching_requests_are_read_between_renders(tmp_path):
    # On Windows a read pending on stdin's pipe can stall a render that touches it (a
    # subprocess inherits it) until the next request: so no read may be pending then.
    import threading

    src = write_doc(tmp_path)
    reading = threading.Event()
    seen = {"threads": set(), "read_during_render": False}

    class Stdin:
        def __init__(self, lines):
            self.lines = iter(lines)

        def __iter__(self):
            return self

        def __next__(self):
            seen["threads"].add(threading.current_thread().name)
            reading.set()
            try:
                return next(self.lines)
            finally:
                reading.clear()

    app = Ymprint()

    @app.before_render
    def check(event):
        seen["read_during_render"] |= reading.is_set()

    requests = [json.dumps({"id": i, "cmd": "render", "source": str(src)}) + "\n" for i in (1, 2)]
    stdout = io.StringIO()
    assert run_daemon(app, stdin=Stdin(requests), stdout=stdout, watch=False) == 0
    events = [json.loads(line)["event"] for line in stdout.getvalue().splitlines()]
    assert events.count("rendered") == 2
    assert seen["threads"] == {threading.main_thread().name}
    assert not seen["read_during_render"]


# --- one daemon for any folder, stdin kept for requests, inspect (0.25.2) ---------------------

PY_DOC = """\
Notes:
  - _py:
      source: {source}
  - The value is {{{{ d }}}}
"""


def test_a_render_runs_in_its_documents_folder(tmp_path, monkeypatch):
    docs = tmp_path / "calcs"
    docs.mkdir()
    (docs / "load.txt").write_text("12")
    src = write_doc(docs, text=PY_DOC.format(source="d = int(open('load.txt').read())"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    code, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src)})
    rendered = [e for e in events if e["event"] == "rendered"]
    assert rendered and rendered[0]["ok"], rendered
    assert os.getcwd() == str(elsewhere)  # and it came back
    assert "any_folder" in events[0]["features"]


def test_inspect_reports_the_variables_and_leaves_the_app_as_it_was(tmp_path):
    from ymprint.blocks import table_block
    from ymprint import content_converters as cc

    app = Ymprint()

    @app.block("_double")
    def double(block_key, block_value, context):  # a custom app's own block
        context["vars"]["twice"] = 2 * int(block_value)
        return []

    hooks = list(app.hooks.on_context)
    render_template = cc.render_template
    src = write_doc(tmp_path, text="Notes:\n  - _double: 21\n  - _py:\n      source: d = twice + 0\n  - d is {{ d }} and {{ e }}\n")
    code, events = converse(app, {"id": 3, "cmd": "inspect", "source": str(src)})
    report = next(e for e in events if e["event"] == "inspected")
    assert report["id"] == 3 and report["error"] is None
    names = {v["name"]: v for v in report["vars"]}
    assert names["d"]["repr"] == "42" and names["d"]["source"] == "_py"
    assert names["twice"]["source"] == "_double"
    assert report["templates"]["d"][0]["output"] == "42"
    assert "undefined" in report["templates"]["e"][0]
    assert [b["key"] for b in report["blocks"]] == ["_double", "_py"]
    # Nothing of the inspection stays behind in a daemon that keeps running.
    assert app.hooks.on_context == hooks and "render_blocks" not in vars(app)
    assert cc.render_template is render_template and table_block.render_template is render_template


def test_inspect_reads_unsaved_text(tmp_path):
    src = write_doc(tmp_path, text=PY_DOC.format(source="d = 1"))
    code, events = converse(Ymprint(), {"id": 1, "cmd": "inspect", "source": str(src), "text": PY_DOC.format(source="d = 7")})
    report = next(e for e in events if e["event"] == "inspected")
    assert {v["name"]: v["repr"] for v in report["vars"]}["d"] == "7"


def test_inspect_reports_what_an_include_leaves(tmp_path):
    # A later block (an include, say) can use what an earlier include set: YmStudio
    # reads the names before each block from this report.
    from ymprint import story_builder

    build_include = story_builder.build_include
    (tmp_path / "total.yml").write_text("_vars:\n  n: 1\n_content:\n  - _py:\n      source: total = n * 2\n")
    src = write_doc(tmp_path, text=(
        "Notes:\n"
        f"  - _include: {{path: {tmp_path / 'total.yml'}, with: {{n: 4}}}}\n"
        f"  - _include: {{path: {tmp_path / 'total.yml'}, namespace: t2}}\n"
        "  - _py:\n      source: s = total + t2['total']\n"
    ))
    code, events = converse(Ymprint(), {"id": 1, "cmd": "inspect", "source": str(src)})
    report = next(e for e in events if e["event"] == "inspected")
    assert report["error"] is None
    mine = [b for b in report["blocks"] if not b.get("include")]
    assert [b["key"] for b in mine] == ["_include", "_include", "_py"]
    assert {"n", "total"} <= set(mine[0]["defined"])
    assert mine[1]["defined"] == ["t2"] and "total" in mine[1]["available"]
    assert {"total", "t2"} <= set(mine[2]["available"])
    # The partial's own block is still reported, and marked.
    assert any(b["key"] == "_py" and b.get("include") for b in report["blocks"])
    assert story_builder.build_include is build_include


def test_inspect_reports_what_ran_before_an_error(tmp_path):
    src = write_doc(tmp_path, text="Notes:\n  - _py:\n      source: a = 1\n  - _py:\n      source: b = 1 / 0\n")
    code, events = converse(Ymprint(), {"id": 1, "cmd": "inspect", "source": str(src)})
    report = next(e for e in events if e["event"] == "inspected")
    assert "ZeroDivisionError" in report["error"]
    assert "a" in {v["name"] for v in report["vars"]}


def test_a_program_the_document_starts_doesnt_read_the_requests(tmp_path):
    # A real daemon process, whose document starts a program that reads stdin to its end.
    # Sharing the request pipe, that program would wait for the editor's next request
    # (and swallow it); with stdin kept for the requests, it reads nothing at once.
    import subprocess
    import sys
    import threading

    reader = "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import sys; sys.stdin.read()'])"
    own = "import sys; sys.stdin.read()"  # the document's own Python reading stdin
    src = write_doc(tmp_path, text=PY_DOC.format(source=json.dumps(f"{reader}\n{own}\nd = 1")))
    daemon = subprocess.Popen(
        [sys.executable, "-c", "from ymprint.cli.main import app; app()", "daemon", "--no-watch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=tmp_path,
    )
    lines: list[str] = []
    done = threading.Event()

    def read():
        for line in daemon.stdout:
            lines.append(line)
            if '"rendered"' in line or '"pong"' in line:
                done.set()

    threading.Thread(target=read, daemon=True).start()
    try:
        daemon.stdin.write(json.dumps({"id": 1, "cmd": "render", "source": str(src)}) + "\n")
        daemon.stdin.flush()
        assert done.wait(60), "the render waited on the request pipe"
        rendered = json.loads(next(l for l in lines if '"rendered"' in l))
        assert rendered["ok"], rendered
        # The next request is the daemon's, not swallowed by the program.
        done.clear()
        daemon.stdin.write(json.dumps({"id": 2, "cmd": "ping"}) + "\n")
        daemon.stdin.flush()
        assert done.wait(20) and any('"pong"' in l for l in lines)
    finally:
        daemon.stdin.close()
        daemon.wait(20)


def test_a_rendered_deck_carries_its_slide_map(tmp_path):
    src = write_doc(tmp_path, "deck.yml", "_doc:\n  page-size: [960, 540]\n  slides: true\nFirst:\n  - A\nSecond:\n  - _slide: two-column\n  - B\n  - _frame: right\n  - C\n")
    note = write_doc(tmp_path)
    _, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src)}, {"id": 2, "cmd": "render", "source": str(note)})
    assert "slides" in events[0]["features"]
    deck, report = [e for e in events if e["event"] == "rendered"]
    assert [p["layout"] for p in deck["slides"]["pages"]] == ["default", "two-column"]
    assert [f["name"] for f in deck["slides"]["pages"][1]["frames"]] == ["title", "left", "right"]
    assert "slides" not in report


def test_reports_the_page_for_the_drawing_editor(tmp_path):
    """The page, the first template's margins and the content box, in points: also when the render fails."""
    good = write_doc(tmp_path)
    bad = write_doc(tmp_path, name="bad.yml", text="Title:\n  - _p: {}\n")
    _, events = converse(Ymprint(), {"cmd": "render", "source": str(good)}, {"cmd": "render", "source": str(bad)})
    done = [e for e in events if e["event"] == "rendered"]
    assert [d["ok"] for d in done] == [True, False]
    for d in done:
        page = d["page"]
        # The default: A4, 72 pt margins.
        assert page["size"] == [595.2755905511812, 841.8897637795277]
        assert page["margins"] == {"top": 72.0, "right": 72.0, "bottom": 72.0, "left": 72.0}
        assert page["content"]["width"] == page["size"][0] - 144
        assert page["content"]["height"] == page["size"][1] - 144


def test_a_program_the_document_starts_doesnt_write_into_the_messages(tmp_path):
    # A real daemon process, whose document starts programs that write to fd 1 (with no
    # newline, so their text would run into the next message) and writes there itself.
    import subprocess
    import sys

    code = (
        "import os, subprocess, sys\n"
        "subprocess.run([sys.executable, '-c', 'import sys; sys.stdout.write(\"from a program\")'])\n"
        "os.write(1, b'straight to fd 1')\n"
        "import matplotlib; backend = matplotlib.get_backend()\n"
    )
    src = write_doc(tmp_path, text=PY_DOC.format(source=json.dumps(code)))
    daemon = subprocess.Popen(
        [sys.executable, "-c", "from ymprint.cli.main import app; app()", "daemon", "--no-watch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path,
    )
    requests = [{"id": 1, "cmd": "render", "source": str(src)}, {"id": 2, "cmd": "inspect", "source": str(src)}]
    out, err = daemon.communicate("".join(json.dumps(r) + "\n" for r in requests), timeout=120)
    messages = [json.loads(line) for line in out.splitlines() if line.strip()]  # every line is JSON
    rendered = next(m for m in messages if m.get("event") == "rendered")
    assert rendered["ok"], rendered
    assert "from a program" in err and "straight to fd 1" in err
    inspected = next(m for m in messages if m.get("event") == "inspected")
    assert {v["name"]: v["repr"] for v in inspected["vars"]}["backend"].lower() == "agg"


def test_a_render_with_report_returns_the_pdf_and_the_report_from_one_run(tmp_path):
    runs = tmp_path / "runs.txt"
    code = (
        f"open({str(runs)!r}, 'a').write('run\\n')\n"
        "d = 21 * 2\n"
        "print('d is', d)\n"
        "{'d': d}\n"
    )
    src = write_doc(tmp_path, text=PY_DOC.format(source=json.dumps(code)))
    _, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src), "report": True})
    rendered = next(e for e in events if e["event"] == "rendered")
    assert rendered["ok"], rendered
    assert runs.read_text() == "run\n"  # one run for the PDF and the report
    report = rendered["report"]
    assert {v["name"]: v.get("json") for v in report["vars"]}["d"] == 42
    [py] = [b for b in report["blocks"] if b["key"] == "_py"]
    assert py["outputs"] == [
        {"type": "stream", "name": "stdout", "text": "d is 42\n"},
        {"type": "display", "mime": "text/plain", "data": "{'d': 42}", "type_name": "dict"},
    ]
    assert py["ms"] >= 0
    assert report["templates"]["d"][0]["output"] == "42"


def test_a_render_without_report_has_none(tmp_path):
    src = write_doc(tmp_path, text=PY_DOC.format(source=json.dumps("d = 1")))
    _, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src)})
    assert "report" not in next(e for e in events if e["event"] == "rendered")


def test_a_failed_render_reports_what_ran_and_the_error_on_its_block(tmp_path):
    text = """\
Notes:
  - _py:
      source: "print('first')\\nok = 1"
  - _py:
      source: "print('second')\\n1 / 0"
"""
    src = write_doc(tmp_path, text=text)
    _, events = converse(Ymprint(), {"id": 1, "cmd": "render", "source": str(src), "report": True})
    rendered = next(e for e in events if e["event"] == "rendered")
    assert not rendered["ok"]
    report = rendered["report"]
    assert "ZeroDivisionError" in report["error"]
    first, second = [b for b in report["blocks"] if b["key"].startswith("_py")]
    assert first["outputs"] == [{"type": "stream", "name": "stdout", "text": "first\n"}]
    assert second["outputs"][0]["text"] == "second\n"
    assert second["outputs"][-1]["type"] == "error" and "ZeroDivisionError" in second["outputs"][-1]["text"]


def test_inspect_reports_outputs_too(tmp_path):
    src = write_doc(tmp_path, text=PY_DOC.format(source=json.dumps("d = 1\nprint('hi')")))
    _, events = converse(Ymprint(), {"id": 1, "cmd": "inspect", "source": str(src)})
    [py] = [b for b in events[-2 if events[-1]["event"] == "bye" else -1]["blocks"] if b["key"] == "_py"]
    assert py["outputs"] == [{"type": "stream", "name": "stdout", "text": "hi\n"}]


def test_ready_lists_render_report_and_outputs():
    _, events = converse(Ymprint())
    assert {"render_report", "outputs"} <= set(events[0]["features"])


def test_init_starts_a_project_from_the_apps_template(tmp_path):
    template = tmp_path / "template"
    template.mkdir()
    (template / "config.yml").write_text("_vars:\n  office: Fake & Co\n")
    (template / "project.yml").write_text("client: someone\n")
    app = Ymprint(name="des", project_template=template)
    _, events = converse(app, {"id": 1, "cmd": "init", "path": str(tmp_path / "jobs" / "1753")})
    done = next(e for e in events if e.get("id") == 1)
    assert done["event"] == "initialized"
    config = tmp_path / "jobs" / "1753" / "1753.ymprint.yml"
    assert done["config"] == str(config)
    assert done["copied"] == ["project.yml"]
    assert "Fake & Co" in config.read_text()
    assert "init" in events[0]["features"]


def test_init_refuses_a_folder_already_in_a_project(tmp_path):
    (tmp_path / "job.ymprint.yml").write_text("_data:\n")
    _, events = converse(Ymprint(), {"id": 1, "cmd": "init", "path": str(tmp_path / "sub")})
    done = next(e for e in events if e.get("id") == 1)
    assert done["event"] == "error"


def test_partial_lists_and_reads_a_documents_partials(tmp_path):
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "beam.yml").write_text("_vars:\n  span: 6.0  # m, the clear span\nCheck:\n  - '{{ span }}'\n")
    doc = tmp_path / "note.yml"
    doc.write_text("_data:\n  beam: lib/beam.yml\nNotes:\n  - hi\n")
    _, events = converse(
        Ymprint(),
        {"id": 1, "cmd": "partial", "doc": str(doc)},
        {"id": 2, "cmd": "partial", "doc": str(doc), "name": "beam"},
        {"id": 3, "cmd": "partial", "doc": str(doc), "name": "nosuch"},
    )
    names, beam, missing = (next(e for e in events if e.get("id") == i) for i in (1, 2, 3))
    assert names == {"event": "partial", "id": 1, "partials": ["beam"], "error": None, "reader": "ymprint"}
    assert beam["error"] is None
    assert beam["params"] == [{"name": "span", "default": 6.0, "note": "m, the clear span"}]
    assert missing["partials"] == ["beam"] and "nosuch" in missing["error"]


def test_project_requests_run_in_the_projects_folder(tmp_path, monkeypatch):
    # An app whose add hook finds the project from the working folder, as a command run
    # inside the project would; the daemon itself runs elsewhere ("any_folder").
    root = tmp_path / "job"
    (root / "docs").mkdir(parents=True)
    (root / "job.ymprint.yml").write_text("_data:\n")
    elsewhere = tmp_path / "temp"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    app = Ymprint(name="des")
    seen = []

    @app.before_add
    def needs_a_project_here(event):
        seen.append(Path.cwd())
        if not list(Path.cwd().glob("*.ymprint.yml")):
            raise ValueError("Please navigate into a project directory to use this action.")

    _, events = converse(app, {"id": 1, "cmd": "add", "path": str(root / "docs" / "calc.yml")})
    done = next(e for e in events if e.get("id") == 1)
    assert done["event"] == "added", done
    assert seen == [root.resolve()]
    assert Path.cwd() == elsewhere  # and back again
