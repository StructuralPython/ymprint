"""``ym daemon``: live mode for editors, spoken in JSON lines.

The daemon keeps the application loaded and renders on request, so an editor
pays for Python's imports once rather than on every preview. It reads one JSON
object per line on stdin and writes one per line on stdout; anything else
(prints from a document's Python, warnings, the output of programs it starts)
goes to stderr. matplotlib draws off-screen (``MPLBACKEND=Agg`` unless set). It ends when stdin
closes, so it never outlives the editor that started it.

Requests (``id`` is optional and echoed back in the reply)::

    {"id": 1, "cmd": "render", "source": "note.yml"}
        optional: "dest", "config", "vars": {...}, "only": {...},
        "text": the document's unsaved text, rendered as if it were the file,
        "report": true — the reply also carries what "inspect" reports
        (variables, blocks with their `_py` outputs, templates), from this
        same render, as "report"
    {"id": 2, "cmd": "forget", "source": "note.yml"}   # end that document's session
    {"id": 3, "cmd": "ping"}
    {"id": 4, "cmd": "project", "path": "note.yml"}    # the project around a file or folder
    {"id": 5, "cmd": "add", "path": "6-docs/check.yml"} # optional: "notes": true;
                                                       # "partial": NAME (or true: the file's stem);
                                                       # "data": NAME (or true), a data file
    {"id": 6, "cmd": "build", "path": "."}             # optional: "targets": [...], "all": true
    {"id": 7, "cmd": "remove", "path": "calcs/b.yml"}  # out of the config; optional: "delete": true
    {"id": 8, "cmd": "rename", "path": "calcs/b.yml", "to": "calcs/b2.yml"}  # a folder too ("rename_folder")
    {"id": 9, "cmd": "inspect", "source": "note.yml"}  # its variables; optional: "text"
    {"id": 10, "cmd": "pdf", "path": "arch/A-set.pdf"}  # its pages; optional: "thumbs": px
    {"id": 11, "cmd": "underlay", "path": "arch/A-set.pdf", "page": 2}
        a page for the drawing editor to show and snap to: its image and its
        cleaned lines (pdf_underlay.py); optional: "image_px" (longest side),
        "clip": [x0, y0, x1, y1] (points: an image of that part only),
        "lines": false (the image only)
    {"id": 12, "cmd": "init", "path": "jobs/1753"}       # start a project there, from this
                                                       # app's project template
    {"id": 13, "cmd": "partial", "doc": "note.yml", "name": "beam_check"}
        what a partial takes and gives, found as the document's `_include`
        would find it (a `_data` name, or an absolute path); with no "name",
        only the names of the document's partials
    {"id": 14, "cmd": "block", "path": "partials/beam_check.yml", "code": "_beamcheck"}
        make the partial a block of its project, as `ymproj block` does
        ("partial_blocks"); "remove": "_beamcheck" (and any "path" in the
        project) takes a block out
    {"id": 15, "cmd": "choices", "code": "_address", "value": {"country": "Canada"}, "doc": "note.yml"}
        the values each field of the block may take, given the fields set in
        "value", from the block's choices function ("block_choices"); "code"
        may be the whole key (`_address_home`); "doc" (optional) is where the
        block is, for a function that reads the project's files
    {"cmd": "quit"}

Events::

    {"event": "ready", "protocol": 1, "app": "ymprint", "ymprint": "0.21.0", "watch": true}
    {"event": "rendering", "id": 1, "source": "...", "trigger": null}
    {"event": "rendered", "id": 1, "ok": true, "source": "...", "pdf": "...",
     "destination": "...", "trigger": null, "ms": 31, "locked": false,
     "inputs": [...], "warnings": [...], "slides": {...},  # "slides": a deck's layouts and
                                                             # where each slide's frames landed
     "page": {"size": [w, h], "margins": {...}, "content": {"width", "height"}},  # points
     "report": {"vars": [...], "blocks": [...], "templates": {...}, "error": null}}  # with "report": true
    {"event": "rendered", "ok": false, ..., "error": {"kind": "authoring",
     "type": "BlockError", "message": "...", "text": "...", "block": "_p"}}
    {"event": "project", "id": 4, "root": "...", "config": "...", "steps": [...], "sources": [...], "blocks": [...]}  # blocks: "partial_blocks"
    {"event": "choices", "id": 15, "code": "_address", "fields": {"province": {"choices":
     [{"value": "AB", "label": "Alberta"}, ...], "note": null}}, "error": null}  # fields not
                                                 # named are not narrowed; "error": as text
    {"event": "initialized", "id": 12, "config": "...", "copied": [...]}
    {"event": "partial", "id": 13, "partials": [...], "error": null, "path": "...", "params": [...],
     "needs": [...], "creates": [...], ...}   # "error": a partial that can't be read, as text
    {"event": "added", "id": 5, "path": "...", "existing": false, "registered": [...], "notes": [...]}
    {"event": "removed", "id": 7, "relative": "...", "changes": [...], "still_built_by": null,
     "readers": [...], "notes": [...], "deleted": false}
    {"event": "renamed", "id": 8, "old": "...", "new": "...", "path": "...", "changes": [...], "notes": [...]}
    {"event": "step", "id": 6, "step": "...", "path": "...", "status": "built", "seconds": 0.4, ...}
    {"event": "built", "id": 6, "ok": true, "seconds": 1.2, "counts": {...}, "steps": [...]}
    {"event": "forgotten" | "pong" | "bye", "id": ...}
    {"event": "inspected", "id": 9, "vars": [...], "blocks": [...], "templates": {...}, "error": null}
    {"event": "pdf", "id": 10, "path": "...", "pages": [{"page": 1, "size": [w, h], "label": "", "rotation": 0, "thumb": "data:..."}]}
    {"event": "underlay", "id": 11, "path": "...", "page": 2, "size": [w, h],
     "image": {"url": "data:image/png;base64,...", "box": [x0, y0, x1, y1], "dpi": 143},
     "lines": [[x0, y0, x1, y1], ...], "curves": [[x, y, ...], ...],
     "scales": [{"text": "1/2\" = 1'-0\"", "box": [...]}], "counts": {...}}  # points, as the page is shown
    {"event": "error", "id": 4, "message": "..."}    # a request it couldn't act on

Each render (and inspection) runs in its document's folder, so the daemon can
be started anywhere ("any_folder" in its features), and an editor needs only
one. The document's Python, and any program it starts, read an empty stdin:
the requests stay the daemon's.

With watching on (the default), every document rendered once is also
re-rendered when it, its config or the files it read change; those renders
come as ``rendering``/``rendered`` events without an ``id`` and with the
changed file as ``trigger``.
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Iterator, Optional

from rich.console import Console

from ..errors import YamlSyntaxError, YmprintAuthoringError
from ..live_session import LiveResult, LiveSession, select_parameter_set
from ..scaffold import ScaffoldError
from ..render import RenderCallbackError
from .error_display import format_authoring_error

if TYPE_CHECKING:
    from ..app import Ymprint

PROTOCOL = 1
# What this daemon can do beyond protocol 1's first release (ymprint 0.21).
FEATURES = ["text", "block_occurrence", "project", "add", "build", "remove", "rename", "inspect", "any_folder", "slides", "nested_frame", "page", "drawing", "add_partial", "render_report", "outputs", "underlay", "init", "partial", "add_data", "conditional", "project_path", "rename_folder", "partial_blocks", "block_choices"]

# Seconds between polls of the watched files.
POLL_INTERVAL = 0.25


def error_info(exc: BaseException) -> dict:
    """A failed render's error as JSON: its kind, type, message and full text."""
    from .live import format_error

    if isinstance(exc, YmprintAuthoringError):
        kind = "authoring"
        renderable = format_authoring_error(exc, again="render again")
    elif isinstance(exc, RenderCallbackError):
        kind = "hook"
        renderable = format_error(exc)
    else:
        kind = "render"
        renderable = format_error(exc)
    console = Console(file=io.StringIO(), record=True, width=100, color_system=None, legacy_windows=False)
    console.print(renderable)
    info: dict[str, Any] = {
        "kind": kind,
        "type": type(getattr(exc, "original", None) or exc).__name__ if kind == "hook" else type(exc).__name__,
        "message": str(exc),
        "text": console.export_text().rstrip(),
    }
    if getattr(exc, "block_key", None) is not None:
        info["block"] = exc.block_key
    if getattr(exc, "block_occurrence", None) is not None:
        # The how-manyth block with that key in its document (1 for the first).
        info["occurrence"] = exc.block_occurrence
    chain = getattr(exc, "include_chain", None)
    if chain:
        # The error is in a partial: these are the files, outermost first.
        info["include_chain"] = [str(p) for p in chain if p is not None]
    if isinstance(exc, YamlSyntaxError):
        info.update(file=str(exc.filepath), line=getattr(exc, "line", None), column=getattr(exc, "column", None))
    return info


def result_message(result: LiveResult, request_id: Any = None) -> dict:
    message: dict[str, Any] = {
        "event": "rendered",
        "ok": result.ok,
        "source": str(result.source.resolve()),
        "pdf": str(result.pdf.resolve()),
        "destination": str(result.destination.resolve()),
        "trigger": str(result.trigger) if result.trigger else None,
        "ms": round(result.seconds * 1000),
        "locked": result.locked,
        "inputs": [str(p) for p in result.inputs],
        "warnings": result.warnings,
    }
    slides = result.event.slides if result.event is not None else None
    if slides is not None:
        message["slides"] = slides
    # The page (also when the render failed after reading the page setup).
    page = result.event.page if result.event is not None else None
    if page is not None:
        message["page"] = page
    if request_id is not None:
        message["id"] = request_id
    if result.error is not None:
        message["error"] = error_info(result.error)
    return message


@contextmanager
def in_folder(folder: Path) -> Iterator[None]:
    """Runs the body in 'folder', where a document's Python opens relative files, and comes back."""
    try:
        here = os.getcwd()
    except OSError:  # the folder it started in was removed
        here = None
    os.chdir(folder)
    try:
        yield
    finally:
        if here is not None:
            try:
                os.chdir(here)
            except OSError:
                pass


def in_project(request: dict):
    """
    Runs a project request (project, add, remove, rename, build, init) in the
    project's folder, as `ymproj` is run from inside the project: an app's hooks
    may look for the project from the working folder (Path.cwd()), and the
    daemon may have been started anywhere ("any_folder"). Outside a project,
    the folder of the path asked about (or its nearest one that exists).
    """
    from ..scaffold import nearest_existing

    start = _start(request)
    config = _project_config(start)
    return in_folder(config.parent if config is not None else nearest_existing(start if start.is_dir() else start.parent))


class Daemon:
    """The daemon's state: its sessions (one per document) and its output."""

    def __init__(self, app: "Ymprint", out: IO[str], *, watch: bool = True):
        self.app = app
        self.out = out
        self.watch = watch
        # Keyed by the source's resolved path; each remembers its request's options.
        self.sessions: dict[Path, tuple[tuple, LiveSession]] = {}

    def send(self, message: dict) -> None:
        # ASCII-only JSON reads the same whatever encoding the pipe has.
        self.out.write(json.dumps(message, ensure_ascii=True) + "\n")
        self.out.flush()

    def session_for(self, request: dict) -> LiveSession:
        source = request.get("source")
        if not isinstance(source, str) or not source:
            raise ValueError("a render needs a 'source': the document's path")
        path = Path(source)
        if not path.is_file():
            raise ValueError(f"no such document: {source}")
        dest, config = request.get("dest"), request.get("config")
        vars, only = dict(request.get("vars") or {}), dict(request.get("only") or {})
        options = (dest, config, json.dumps(vars, sort_keys=True, default=str), json.dumps(only, sort_keys=True, default=str))
        key = path.resolve()
        if key in self.sessions:
            known, session = self.sessions[key]
            if known == options:
                return session
            self.forget(key)
        params: dict = {}
        if only:
            params, dest = select_parameter_set(self.app, path, config, only, dest)
            vars = {**params, **vars}
        session = LiveSession(self.app, path, dest, config, vars=vars, params=params)
        self.sessions[key] = (options, session)
        return session

    def forget(self, key: Path) -> None:
        _, session = self.sessions.pop(key)
        problem = session.close()
        if problem:
            print(problem, file=sys.stderr)

    def render(
        self, session: LiveSession, trigger: Optional[Path] = None, request_id: Any = None, text: Optional[str] = None,
        report: bool = False,
    ) -> None:
        started: dict[str, Any] = {
            "event": "rendering",
            "source": str(session.source.resolve()),
            "trigger": str(trigger) if trigger else None,
        }
        if request_id is not None:
            started["id"] = request_id
        self.send(started)
        with in_folder(session.source.resolve().parent):
            if not report:
                result = session.render(trigger, text=text)
                self.send(result_message(result, request_id))
                return
            from ..inspect_vars import reporting

            with reporting(self.app, session.source, text) as recorder:
                result = session.render(trigger, text=text)
            error = None if result.error is None else f"{type(result.error).__name__}: {result.error}"
            details = recorder.result(error)
        message = result_message(result, request_id)
        # Values are described as text already; default=str covers anything a hook left.
        message["report"] = json.loads(json.dumps(details, default=str))
        self.send(message)

    def inspect(self, request: dict, request_id: Any) -> None:
        from ..inspect_vars import inspect_document
        from ..project_path import use_project_path

        source = request.get("source")
        if not isinstance(source, str) or not source:
            raise ValueError("an inspection needs a 'source': the document's path")
        path = Path(source).resolve()
        text = request.get("text")
        if text is not None and not isinstance(text, str):
            raise ValueError("'text' is the document's text, a string")
        if text is None and not path.is_file():
            raise ValueError(f"no such document: {source}")
        with in_folder(path.parent):
            use_project_path(path)
            report = inspect_document(self.app, path, text)
        # Values are described as text already; default=str covers anything a hook left.
        self.send({"event": "inspected", "id": request_id, **json.loads(json.dumps(report, default=str))})

    def handle(self, line: str) -> bool:
        """Act on one request line; return False when the daemon should stop."""
        request_id = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("each request is a JSON object")
            request_id = request.get("id")
            cmd = request.get("cmd")
            if cmd == "render":
                text = request.get("text")
                if text is not None and not isinstance(text, str):
                    raise ValueError("'text' is the document's text, a string")
                self.render(self.session_for(request), request_id=request_id, text=text, report=request.get("report") is True)
            elif cmd == "inspect":
                self.inspect(request, request_id)
            elif cmd == "project":
                with in_project(request):
                    self.send({"event": "project", "id": request_id, **project_info(self.app, request)})
            elif cmd == "add":
                with in_project(request):
                    self.send({"event": "added", "id": request_id, **add_document(self.app, request)})
            elif cmd == "init":
                with in_project(request):
                    self.send({"event": "initialized", "id": request_id, **init_project(self.app, request)})
            elif cmd == "partial":
                self.send({"event": "partial", "id": request_id, **partial_info(request)})
            elif cmd == "remove":
                with in_project(request):
                    self.send({"event": "removed", "id": request_id, **remove_document(self.app, request)})
            elif cmd == "rename":
                with in_project(request):
                    self.send({"event": "renamed", "id": request_id, **rename_document(self.app, request)})
            elif cmd == "choices":
                self.send({"event": "choices", "id": request_id, **block_choices(self.app, request)})
            elif cmd == "block":
                with in_project(request):
                    self.send({"event": "blocked", "id": request_id, **block_partial(self.app, request)})
            elif cmd == "build":
                with in_project(request):
                    self.send({"event": "built", "id": request_id, **build_project(self.app, request, self.send, request_id)})
            elif cmd == "pdf":
                from ..pdf_underlay import pdf_pages

                path = _pdf_path(request)
                self.send({"event": "pdf", "id": request_id, "path": str(path), **pdf_pages(path, _int(request, "thumbs", 0))})
            elif cmd == "underlay":
                from ..pdf_underlay import MAX_IMAGE_PX, page_underlay

                path = _pdf_path(request)
                found = page_underlay(path, request.get("page"), image_px=_int(request, "image_px", MAX_IMAGE_PX),
                                      lines=request.get("lines", True) is not False, clip=request.get("clip"))
                self.send({"event": "underlay", "id": request_id, "path": str(path), **found})
            elif cmd == "forget":
                key = Path(str(request.get("source", ""))).resolve()
                if key in self.sessions:
                    self.forget(key)
                self.send({"event": "forgotten", "id": request_id})
            elif cmd == "ping":
                self.send({"event": "pong", "id": request_id})
            elif cmd == "quit":
                return False
            else:
                raise ValueError(f"unknown cmd {cmd!r}: use render, inspect, forget, project, add, remove, rename, build, pdf, underlay, ping or quit")
        except (ValueError, OSError, YmprintAuthoringError, ScaffoldError) as exc:
            self.send({"event": "error", "id": request_id, "message": str(exc)})
        return True

    def poll(self) -> None:
        for _, session in list(self.sessions.values()):
            changes = session.poll()
            if changes:
                self.render(session, trigger=changes[0])

    def close(self) -> int:
        code = 0
        for key in list(self.sessions):
            _, session = self.sessions.pop(key)
            problem = session.close()
            if problem:
                print(problem, file=sys.stderr)
                code = 1
        return code


def _pdf_path(request: dict) -> Path:
    path = request.get("path")
    if not isinstance(path, str) or not path:
        raise ValueError("a PDF request needs a 'path': the PDF's path")
    return Path(path).resolve()


def _int(request: dict, key: str, default: int) -> int:
    value = request.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 20000:
        raise ValueError(f"{key!r} is a whole number of pixels, 0 to 20000")
    return value


def _start(request: dict) -> Path:
    """The request's 'path' (a file or folder in the project), made absolute."""
    path = request.get("path")
    if not isinstance(path, str) or not path:
        raise ValueError("this request needs a 'path': a file or folder in the project")
    return Path(path).expanduser().absolute()


def _project_config(start: Path) -> Optional[Path]:
    from ..scaffold import find_project_config

    return find_project_config(start if start.is_dir() else start.parent)


def project_info(app: "Ymprint", request: dict) -> dict:
    """The project around 'path': its documents and scripts with their build status, and data sources."""
    from ..scaffold import list_project

    config = _project_config(_start(request))
    if config is None:
        return {"root": None}
    listing = list_project(app, config)
    root = listing.root
    return {
        "root": str(root),
        "config": str(listing.config_path),
        "name": listing.config_path.name,
        "problem": listing.problem,
        "steps": [
            {
                "id": step.id, "path": str((root / step.id).resolve()), "kind": step.kind,
                "origin": step.origin, "status": step.status, "reasons": list(step.reasons),
            }
            for step in listing.steps
        ],
        "sources": [
            {"name": s.name, "origin": s.origin, "produced": s.produced, "exists": s.exists, "partial": s.partial}
            for s in listing.sources
        ],
        "blocks": _project_blocks(config),
    }


def _project_blocks(config: Path) -> list[dict]:
    """
    The project's blocks made from partials (`_blocks`): code, `_data` name, the
    partial's path and parameters, or the problem that keeps it from being used.
    """
    from ..partial_blocks import PartialBlockError, config_blocks
    from ..partials import catalog_for

    try:
        blocks = config_blocks([config], catalog_for(config.parent))
    except PartialBlockError as exc:
        return [{"code": None, "source": None, "path": None, "params": [], "problem": str(exc)}]
    found = []
    for code, block in blocks.items():
        entry = {"code": code, "source": block.data_name, "path": None, "params": [], "problem": None}
        try:
            entry["path"] = str(block.partial_path())
            fields = block.ym_schema.model_fields
            entry["params"] = [name for name in fields if name != "vars"]
        except Exception as exc:  # noqa: BLE001 - reported, not raised: the pane shows it
            entry["problem"] = str(exc)
        found.append(entry)
    return found


def init_project(app: "Ymprint", request: dict) -> dict:
    """
    Starts a project in 'path' (made if need be), as the app's `init` does: a
    project config named after the folder, from the app's project template when
    it has one. Refuses the home folder, and a folder already in a project.
    """
    from ..scaffold import ScaffoldError, is_home, start_project

    folder = _start(request)
    if is_home(folder):
        raise ValueError("That is your home folder: a project there would hold everything under it. Choose or make a folder for the project.")
    try:
        started = start_project(folder, template=app.project_template)
    except ScaffoldError as exc:
        raise ValueError(str(exc)) from exc
    return {"config": str(started.config), "copied": list(started.copied)}


def partial_info(request: dict) -> dict:
    """
    What the partial 'name' takes and gives, found as the document 'doc''s
    `_include` would find it (a `_data` name of the document or its project, or
    an absolute path), with the names of the document's partials. Without a
    name, only those names. A partial that can't be read, or isn't there, is
    reported in "error": a half-typed `_include` is ordinary.
    """
    from ..errors import YmprintAuthoringError
    from ..partials import catalog_for, describe, partials_in

    doc = request.get("doc")
    if not isinstance(doc, str) or not doc:
        raise ValueError("this request needs a 'doc': the document whose `_include` is asked about")
    doc_path = Path(doc).expanduser().absolute().resolve()
    name = request.get("name") or ""
    out: dict = {"partials": [], "error": None, "reader": "ymprint"}
    try:
        catalog = catalog_for(doc_path, doc_path)
        out["partials"] = list(partials_in(catalog))
        if not name:
            return out
        source = catalog.sources.get(name)
        if source is not None and source.path is not None:
            path = source.path
        elif Path(name).is_absolute():
            path = Path(name)
        else:
            raise ValueError(f"`{name}` isn't a data name of this document or its project (a relative path isn't allowed)")
        out.update(describe(path, known=catalog.names()).to_dict())
    except Exception as exc:  # noqa: BLE001 - reported to the editor, like a half-typed document's
        own = isinstance(exc, (ValueError, YmprintAuthoringError)) or type(exc).__module__.startswith("ymprint")
        out["error"] = str(exc) if own else f"{type(exc).__name__}: {exc}"
    return out


def add_document(app: "Ymprint", request: dict) -> dict:
    """
    Creates the document or script at 'path' in its project and registers it,
    as `ymproj add` (or the app's `add`) does, the project's `_add` rules
    included. With "partial", it is a partial instead, declared in `_data` under
    that name (true: the file's stem), and the `_add` rules don't apply. With
    "data", a data file (YAML, CSV, ...) declared in `_data` the same way, as
    `ymproj add --data NAME` does. The project must exist.
    """
    from ..scaffold import add_file

    target = _start(request)
    config = _project_config(target)
    if config is None:
        raise ValueError(f"{target} is not in a project: start one with `ymproj init` first")
    if request.get("partial") is not None and request.get("data") is not None:
        raise ValueError("'partial' and 'data' can't both be given")
    role = "data" if request.get("data") is not None else "partial"
    name = request.get(role)
    if name is True:
        # A name from the file's: `mr-calc.yml` is `mr_calc`.
        name = re.sub(r"\W", "_", target.stem)
        name = f"_{name}" if name[:1].isdigit() else name
    if name is not None and not isinstance(name, str):
        raise ValueError(f"'{role}' must be a name or true, got {name!r}")
    result = add_file(
        app, config, target, notes=bool(request.get("notes")),
        data_name=name or None, role=role if name else None,
    )
    if result.written is None:
        raise ValueError("; ".join(result.notes) or f"{target.name} was not added")
    return {
        "path": str(result.written.resolve()),
        "existing": result.existing,
        "registered": list(result.registered),
        "already_built": result.already_built,
        "notes": list(result.notes),
    }


def remove_document(app: "Ymprint", request: dict) -> dict:
    """
    Takes 'path' out of its project's config, as `ymproj remove` does; with
    "delete": true, deletes the file too (an editor may rather use the trash).
    """
    from ..scaffold import remove_file

    target = _start(request)
    config = _project_config(target)
    if config is None:
        raise ValueError(f"{target} is not in a project")
    result = remove_file(app, config, target)
    deleted = False
    if request.get("delete") and target.is_file():
        target.unlink()
        deleted = True
    return {
        "relative": result.relative,
        "changes": list(result.changes),
        "still_built_by": result.still_built_by if not deleted else None,
        "readers": list(result.readers),
        "notes": list(result.notes),
        "deleted": deleted,
    }


def block_partial(app: "Ymprint", request: dict) -> dict:
    """Makes the partial 'path' the block 'code' of its project, or takes the block 'remove' out."""
    from ..scaffold import add_block, remove_block

    source = _start(request)
    config = _project_config(source)
    if config is None:
        raise ValueError(f"{source} is not in a project")
    if request.get("remove"):
        result = remove_block(app, config, str(request["remove"]))
    else:
        code = request.get("code")
        if not isinstance(code, str) or not code:
            raise ValueError("a block needs 'code': its name, e.g. _beamcheck")
        result = add_block(app, config, source, code)
    return {
        "code": result.code, "source": result.data_name, "params": list(result.params),
        "changes": list(result.changes), "notes": list(result.notes),
    }


def block_choices(app: "Ymprint", request: dict) -> dict:
    """
    The choices of each field of the block 'code' (a code or a whole key), given
    the fields set in 'value'. A block without choices has none; a problem working
    them out is returned as 'error', for the editor to show on the card.
    """
    from ..blocks.registry import parse_block_key
    from ..choices import ChoicesContext, choices_function, field_choices, schema_fields
    from ..errors import BlockError

    key = request.get("code")
    parsed = parse_block_key(key) if isinstance(key, str) else None
    if parsed is None:
        raise ValueError("a choices request needs 'code': the block, e.g. _address")
    code = parsed[0]
    doc = request.get("doc")
    convert = app.render_blocks().get(code)
    if convert is None and isinstance(doc, str) and doc:
        # A block the document's project makes from a partial (`_blocks`).
        from ..partial_blocks import project_blocks

        convert = project_blocks(Path(doc).expanduser().absolute().parent).get(code)
    if convert is None:
        return {"code": code, "fields": {}, "error": f"There's no block {code!r}."}
    try:
        fn = choices_function(convert)
    except BlockError as exc:  # a plugin that fails to load
        return {"code": code, "fields": {}, "error": str(exc)}
    if fn is None:
        return {"code": code, "fields": {}, "error": None}
    where = ChoicesContext()
    if isinstance(doc, str) and doc:
        base = Path(doc).expanduser().absolute().parent
        try:
            root = app.project_root(base)
        except Exception:  # noqa: BLE001 - a document outside any project
            root = None
        where = ChoicesContext(base, root)
    try:
        found = field_choices(str(key), fn, request.get("value"), where, schema_fields(convert))
    except BlockError as exc:
        return {"code": code, "fields": {}, "error": str(exc)}
    return {"code": code, "fields": {name: f.as_json() for name, f in found.items()}, "error": None}


def rename_document(app: "Ymprint", request: dict) -> dict:
    """Renames or moves the file or folder 'path' to 'to' in its project, as `ymproj rename` does."""
    from ..scaffold import rename_file, rename_folder

    source = _start(request)
    to = request.get("to")
    if not isinstance(to, str) or not to:
        raise ValueError("a rename needs 'to': the file's new path")
    config = _project_config(source)
    if config is None:
        raise ValueError(f"{source} is not in a project")
    target = Path(to).expanduser()
    target = (target if target.is_absolute() else source.parent / target).absolute()
    result = (rename_folder if source.is_dir() else rename_file)(app, config, source, target)
    return {"old": result.old, "new": result.new, "path": str(target), "changes": list(result.changes), "notes": list(result.notes)}


def build_project(app: "Ymprint", request: dict, send, request_id: Any) -> dict:
    """Runs `ym build` on the project around 'path', sending a "step" event as each step finishes."""
    from ..build import Build

    start = _start(request)
    if _project_config(start) is None:
        raise ValueError(f"{start} is not in a project")
    folder = start if start.is_dir() else start.parent
    step_messages: list[dict] = []

    def report(result) -> None:
        message = step_message(result)
        step_messages.append(message)
        send({"event": "step", "id": request_id, **message})

    build = Build(app, folder, force=bool(request.get("all")), report=report)
    targets = request.get("targets") or []
    try:
        summary = build.run(targets)
    except YmprintAuthoringError as exc:
        return {"ok": False, "seconds": None, "steps": step_messages, "error": error_info(exc)}
    counts = {status: summary.count(status) for status in ("built", "up-to-date", "failed")}
    return {"ok": summary.ok, "seconds": round(summary.seconds, 3), "counts": counts, "steps": step_messages}


def step_message(result) -> dict:
    step = result.step
    message = {
        "step": step.id, "path": str(Path(step.path).resolve()), "kind": step.kind,
        "status": result.status, "reasons": list(result.reasons),
        "seconds": round(result.seconds, 3), "detail": result.detail, "failures": list(result.failures),
    }
    if result.error is not None:
        message["error"] = error_info(result.error)
    return message


def _read_lines(stream: IO[str], lines: "queue.Queue[Optional[str]]") -> None:
    for line in stream:
        lines.put(line)
    lines.put(None)


def _private_stdin() -> Optional[IO[str]]:
    """
    The requests' pipe, kept for the daemon alone: a copy of it that programs
    don't inherit, while stdin itself (fd 0, and on Windows the process's
    standard input handle) becomes the null device. Code in a document that
    reads stdin, or a program it starts, then reads nothing at once, instead of
    waiting on the editor's pipe and swallowing its next request. None when
    stdin isn't a real file (as under a test runner).
    """
    try:
        if sys.stdin is None or sys.stdin.fileno() != 0:
            return None
        requests = os.dup(0)  # not inheritable (PEP 446)
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return None
    try:
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
        if sys.platform == "win32":
            # A child's stdin comes from the standard handle, not fd 0.
            import ctypes
            import msvcrt

            ctypes.windll.kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(0))  # STD_INPUT_HANDLE
        sys.stdin = open(os.devnull, encoding="utf-8")
    except OSError as exc:
        print(f"stdin is shared with the documents' programs: {exc}", file=sys.stderr)
    # Requests are read as UTF-8 whatever the console's code page.
    return open(requests, encoding="utf-8", errors="replace")


def _private_stdout() -> Optional[IO[str]]:
    """
    The messages' pipe, kept for the daemon alone: a copy of stdout that programs
    don't inherit, while stdout itself (fd 1, and on Windows the process's
    standard output handle) becomes a copy of stderr. Output that bypasses
    ``sys.stdout`` (a program the document starts, a C extension's printf) then
    goes to stderr with the document's prints, instead of into the messages
    where it would break a line of JSON. None when stdout isn't a real file
    (as under a test runner).
    """
    try:
        if sys.stdout is None or sys.stdout.fileno() != 1:
            return None
        sys.stdout.flush()
        messages = os.dup(1)  # not inheritable (PEP 446)
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return None
    try:
        os.dup2(2, 1)
        if sys.platform == "win32":
            # A child's stdout goes to the standard handle, not fd 1.
            import ctypes
            import msvcrt

            ctypes.windll.kernel32.SetStdHandle(-11, msvcrt.get_osfhandle(1))  # STD_OUTPUT_HANDLE
    except OSError as exc:
        print(f"stdout is shared with the documents' programs: {exc}", file=sys.stderr)
    return open(messages, "w", encoding="utf-8", newline="\n")


def run_daemon(
    app: "Ymprint",
    source: Optional[str | Path] = None,
    *,
    watch: bool = True,
    stdin: Optional[IO[str]] = None,
    stdout: Optional[IO[str]] = None,
    request: Optional[dict] = None,
) -> int:
    """
    Serve render requests for `app` on stdin/stdout until stdin closes or a
    ``quit`` request. If `source` is given it is rendered first, with the
    options in `request` (``dest``, ``config``, ``vars``, ``only``).
    Returns an exit code: 1 if a locked destination couldn't be saved at the end.
    """
    from .. import __version__

    # Requests are read as UTF-8 whatever the console's code page.
    stdin = stdin or _private_stdin() or io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    out = stdout or _private_stdout() or sys.stdout
    # pyplot in a document draws off-screen: a GUI backend's window (plt.show())
    # would wait for someone to close it, and the daemon with it.
    os.environ.setdefault("MPLBACKEND", "Agg")
    # Prints from the documents' Python must not mix with the messages.
    real_stdout, sys.stdout = sys.stdout, sys.stderr
    daemon = Daemon(app, out, watch=watch)
    try:
        daemon.send({
            "event": "ready", "protocol": PROTOCOL, "app": app.name, "ymprint": __version__,
            "watch": watch, "features": FEATURES,
        })
        if source is not None:
            daemon.handle(json.dumps({**(request or {}), "cmd": "render", "source": str(source)}, default=str))
        if not watch:
            # Read each request here, between renders, so no read of stdin is pending
            # while one runs. On Windows a read blocked on a pipe makes other use of that
            # pipe wait (a subprocess the document starts inherits it), and a render could
            # then stall until the editor sent another request.
            for line in stdin:
                if line.strip() and not daemon.handle(line):
                    break
            code = daemon.close()
            daemon.send({"event": "bye"})
            return code
        # Watching: a thread reads requests, so files can be polled while none comes.
        lines: queue.Queue[Optional[str]] = queue.Queue()
        threading.Thread(target=_read_lines, args=(stdin, lines), daemon=True).start()
        while True:
            try:
                line = lines.get(timeout=POLL_INTERVAL if watch else None)
            except queue.Empty:
                daemon.poll()
                continue
            if line is None or (line.strip() and not daemon.handle(line)):
                break
            if watch:
                daemon.poll()
        code = daemon.close()
        daemon.send({"event": "bye"})
        return code
    except KeyboardInterrupt:
        return daemon.close()
    finally:
        sys.stdout = real_stdout
