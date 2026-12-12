"""``ym daemon``: live mode for editors, spoken in JSON lines.

The daemon keeps the application loaded and renders on request, so an editor
pays for Python's imports once rather than on every preview. It reads one JSON
object per line on stdin and writes one per line on stdout; anything else
(prints from a document's Python, warnings) goes to stderr. It ends when stdin
closes, so it never outlives the editor that started it.

Requests (``id`` is optional and echoed back in the reply)::

    {"id": 1, "cmd": "render", "source": "note.yml"}
        optional: "dest", "config", "vars": {...}, "only": {...}
    {"id": 2, "cmd": "forget", "source": "note.yml"}   # end that document's session
    {"id": 3, "cmd": "ping"}
    {"cmd": "quit"}

Events::

    {"event": "ready", "protocol": 1, "app": "ymprint", "ymprint": "0.21.0", "watch": true}
    {"event": "rendering", "id": 1, "source": "...", "trigger": null}
    {"event": "rendered", "id": 1, "ok": true, "source": "...", "pdf": "...",
     "destination": "...", "trigger": null, "ms": 31, "locked": false,
     "inputs": [...], "warnings": [...]}
    {"event": "rendered", "ok": false, ..., "error": {"kind": "authoring",
     "type": "BlockError", "message": "...", "text": "...", "block": "_p"}}
    {"event": "forgotten" | "pong" | "bye", "id": ...}
    {"event": "error", "id": 4, "message": "..."}    # a request it couldn't act on

With watching on (the default), every document rendered once is also
re-rendered when it, its config or the files it read change; those renders
come as ``rendering``/``rendered`` events without an ``id`` and with the
changed file as ``trigger``.
"""
from __future__ import annotations

import io
import json
import queue
import sys
import threading
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Optional

from rich.console import Console

from ..errors import BlockError, PythonBlockError, YamlSyntaxError, YmprintAuthoringError
from ..live_session import LiveResult, LiveSession, select_parameter_set
from ..render import RenderCallbackError
from .error_display import format_authoring_error

if TYPE_CHECKING:
    from ..app import Ymprint

PROTOCOL = 1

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
    if isinstance(exc, (BlockError, PythonBlockError)):
        info["block"] = exc.block_key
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
    if request_id is not None:
        message["id"] = request_id
    if result.error is not None:
        message["error"] = error_info(result.error)
    return message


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

    def render(self, session: LiveSession, trigger: Optional[Path] = None, request_id: Any = None) -> None:
        started: dict[str, Any] = {
            "event": "rendering",
            "source": str(session.source.resolve()),
            "trigger": str(trigger) if trigger else None,
        }
        if request_id is not None:
            started["id"] = request_id
        self.send(started)
        self.send(result_message(session.render(trigger), request_id))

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
                self.render(self.session_for(request), request_id=request_id)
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
                raise ValueError(f"unknown cmd {cmd!r}: use render, forget, ping or quit")
        except (ValueError, YmprintAuthoringError) as exc:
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


def _read_lines(stream: IO[str], lines: "queue.Queue[Optional[str]]") -> None:
    for line in stream:
        lines.put(line)
    lines.put(None)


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
    stdin = stdin or io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    out = stdout or sys.stdout
    # Prints from the documents' Python must not mix with the messages.
    real_stdout, sys.stdout = sys.stdout, sys.stderr
    daemon = Daemon(app, out, watch=watch)
    try:
        daemon.send({"event": "ready", "protocol": PROTOCOL, "app": app.name, "ymprint": __version__, "watch": watch})
        if source is not None:
            daemon.handle(json.dumps({**(request or {}), "cmd": "render", "source": str(source)}, default=str))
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
