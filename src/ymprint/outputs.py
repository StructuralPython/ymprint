"""
What a `_py` block printed and showed, for an editor's output areas (YmStudio
shows them under each block, like Jupyter's cell outputs). Nothing here reaches
the PDF, and nothing is captured unless an editor asks: `ym build` and
`ym convert` print as they always have.

While a :class:`Capture` is active (see :func:`capturing`), each `_py` block run
records, in order:

- ``{"type": "stream", "name": "stdout" | "stderr", "text": ...}``: what it
  printed, including output that bypasses ``sys.stdout`` (a program it starts);
- ``{"type": "display", "mime": ..., "data": ..., "type_name": ..., "note"?: ...}``:
  the value of a bare expression on its last line (unless it ends with ``;``),
  and each ``ym.display(obj)``;
- ``{"type": "error", "text": ...}``: the short traceback, when it raised.

A value is shown in its first usable format, Jupyter's display methods first:
``_repr_mimebundle_``, then static ``text/html``, ``image/svg+xml``,
``image/png``, ``image/jpeg``, ``text/markdown`` (shown as plain text) and
``text/plain``. LaTeX is never used: ymprint isn't a LaTeX engine. HTML that
needs JavaScript is skipped for the next format, with a note: an editor shows
only static output. A matplotlib ``Figure`` shows as the SVG ``_matplotfig``
prints. Binary data is base64. Sizes are capped per block and per render.
"""
from __future__ import annotations

import base64
import contextlib
import io
import os
import re
import sys
import tempfile
import time
from contextvars import ContextVar
from typing import Any, Iterator, Optional

# Caps: an output area is for reading, and the report crosses a pipe on every render.
MAX_TEXT_CHARS = 200_000   # per block, all streams together; the start and the end are kept
MAX_TEXT_LINES = 5_000
MAX_ITEM_BYTES = 2_000_000  # one displayed value (an image's base64, an HTML table)
MAX_RENDER_BYTES = 8_000_000  # everything one render reports

# Display formats in order of preference. text/latex is deliberately absent.
PREFERRED = ("text/html", "image/svg+xml", "image/png", "image/jpeg", "text/markdown", "text/plain")
REPR_METHODS = {
    "text/html": "_repr_html_",
    "image/svg+xml": "_repr_svg_",
    "image/png": "_repr_png_",
    "image/jpeg": "_repr_jpeg_",
    "text/markdown": "_repr_markdown_",
}
BINARY = {"image/png", "image/jpeg"}

# HTML that would only work with its scripts running.
SCRIPTED = re.compile(r"<script\b|\son[a-z]+\s*=|javascript:", re.I)


class BlockRun:
    """One run of one `_py` block: its outputs, in order, and how long it took."""

    def __init__(self, key: str, capture: "Capture"):
        self.key = key
        self.capture = capture
        self.outputs: list[dict] = []
        self.ms: Optional[float] = None
        self._text_chars = 0
        self._text_lines = 0
        self._text_cut = False
        self._drain = None  # reads output that reached fds 1 and 2 since last time (see _fd_capture)

    def _catch_up(self) -> None:
        """Take in what programs wrote to fds 1 and 2 so far, so outputs keep their order."""
        drain, self._drain = self._drain, None
        if drain is not None:
            try:
                drain()
            finally:
                self._drain = drain

    def write(self, name: str, text: str) -> None:
        self._catch_up()
        if not text:
            return
        if self._text_cut:
            return
        room_chars = MAX_TEXT_CHARS - self._text_chars
        room_lines = MAX_TEXT_LINES - self._text_lines
        lines = text.count("\n")
        if len(text) > room_chars or lines > room_lines:
            text = _head(text, room_chars, room_lines)
            self._text_cut = True
        self._text_chars += len(text)
        self._text_lines += text.count("\n")
        if not self.capture.take(len(text)):
            self._text_cut = True
            return
        last = self.outputs[-1] if self.outputs else None
        if last and last["type"] == "stream" and last["name"] == name:
            last["text"] += text
        else:
            self.outputs.append({"type": "stream", "name": name, "text": text})
        if self._text_cut:
            self.outputs.append({"type": "stream", "name": "stderr",
                                 "text": f"\n… output cut: a block shows at most {MAX_TEXT_LINES:,} lines "
                                         f"or {MAX_TEXT_CHARS:,} characters.\n"})

    def display(self, value: Any) -> None:
        self._catch_up()
        item = display_item(value)
        size = len(item.get("data", ""))
        if size > MAX_ITEM_BYTES:
            item = _too_big(item, f"it is {size / 1e6:.1f} MB, over the {MAX_ITEM_BYTES / 1e6:g} MB limit for one output")
        elif not self.capture.take(size):
            item = _too_big(item, f"this render's outputs passed {MAX_RENDER_BYTES / 1e6:g} MB")
        self.outputs.append(item)

    def error(self, exc: BaseException) -> None:
        self._catch_up()
        self.outputs.append({"type": "error", "text": error_text(exc)})

    def report(self) -> dict:
        return {"outputs": self.outputs, "ms": None if self.ms is None else round(self.ms, 1)}


class Capture:
    """The outputs of one render: each `_py` run, attached to the block entry being reported."""

    def __init__(self):
        self.runs: list[BlockRun] = []
        self.entry: Optional[dict] = None  # set by the inspector around each block it watches
        self._bytes = 0

    def take(self, size: int) -> bool:
        """Count 'size' bytes against the render's cap; False when they don't fit."""
        if self._bytes + size > MAX_RENDER_BYTES:
            return False
        self._bytes += size
        return True

    def start(self, key: str) -> BlockRun:
        run = BlockRun(key, self)
        self.runs.append(run)
        if self.entry is not None and self.entry.get("key") == key:
            self.entry["run"] = run
        return run


CAPTURE: ContextVar[Optional[Capture]] = ContextVar("ymprint_outputs", default=None)
RUN: ContextVar[Optional[BlockRun]] = ContextVar("ymprint_output_run", default=None)


@contextlib.contextmanager
def capturing() -> Iterator[Capture]:
    """Capture `_py` outputs for as long as the block lasts (one render)."""
    capture = Capture()
    token = CAPTURE.set(capture)
    try:
        yield capture
    finally:
        CAPTURE.reset(token)


def display(value: Any) -> None:
    """`ym.display(obj)`: show 'obj' in the block's output area; nothing outside an editor."""
    run = RUN.get()
    if run is not None:
        run.display(value)


@contextlib.contextmanager
def block_run(key: str) -> Iterator[Optional[BlockRun]]:
    """
    Around one `_py` block's code: when outputs are being captured, a BlockRun
    that receives its prints (sys.stdout, sys.stderr, and file descriptors 1 and
    2) and its run time; otherwise None, and nothing changes.
    """
    capture = CAPTURE.get()
    if capture is None:
        yield None
        return
    run = capture.start(key)
    token = RUN.set(run)
    started = time.perf_counter()
    try:
        with _fd_capture(run), contextlib.redirect_stdout(_Stream(run, "stdout")), \
                contextlib.redirect_stderr(_Stream(run, "stderr")):
            yield run
    finally:
        run.ms = (time.perf_counter() - started) * 1000
        RUN.reset(token)


class _Stream(io.TextIOBase):
    """A text stream that writes into a block run (what print() sees)."""

    def __init__(self, run: BlockRun, name: str):
        self.run = run
        self.name = name

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self.run.write(self.name, text)
        return len(text)

    def isatty(self) -> bool:
        return False


@contextlib.contextmanager
def _fd_capture(run: BlockRun) -> Iterator[None]:
    """
    Output written straight to file descriptors 1 and 2 while the block runs (a
    program it starts, a C extension's printf) goes to temporary files, read into
    the run before each of the block's own outputs, so the order holds. Where descriptors can't be redirected
    (no real fds, as under some test runners), this does nothing.
    """
    try:
        saved = [os.dup(1), os.dup(2)]
    except OSError:
        yield
        return
    files = [tempfile.TemporaryFile(), tempfile.TemporaryFile()]
    read = [0, 0]

    def drain() -> None:
        for i, (name, f) in enumerate(zip(("stdout", "stderr"), files)):
            size = os.fstat(f.fileno()).st_size
            if size > read[i]:
                data = os.pread(f.fileno(), size - read[i], read[i]) if hasattr(os, "pread") else _read_at(f, read[i], size)
                read[i] = size
                run.write(name, data.decode("utf-8", errors="replace"))

    handles = _std_handles()
    try:
        for f in sys.__stdout__, sys.__stderr__:
            try:
                f.flush()
            except Exception:
                pass
        os.dup2(files[0].fileno(), 1)
        os.dup2(files[1].fileno(), 2)
        _set_std_handles((1, 2))
        run._drain = drain
        yield
    finally:
        for f in sys.__stdout__, sys.__stderr__:
            try:
                f.flush()
            except Exception:
                pass
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        _restore_std_handles(handles)
        for fd in saved:
            os.close(fd)
        run._drain = None
        drain()
        for f in files:
            f.close()


def _read_at(f, start: int, end: int) -> bytes:
    """f's bytes from 'start' to 'end' (where os.pread is missing: Windows)."""
    f.seek(start)
    return f.read(end - start)


def _std_handles():
    """On Windows, the process's standard output and error handles (children inherit those, not fds)."""
    if sys.platform != "win32":
        return None
    import ctypes

    k = ctypes.windll.kernel32
    return k.GetStdHandle(-11), k.GetStdHandle(-12)


def _set_std_handles(fds) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt

    k = ctypes.windll.kernel32
    k.SetStdHandle(-11, msvcrt.get_osfhandle(fds[0]))
    k.SetStdHandle(-12, msvcrt.get_osfhandle(fds[1]))


def _restore_std_handles(handles) -> None:
    if handles is None:
        return
    import ctypes

    k = ctypes.windll.kernel32
    k.SetStdHandle(-11, handles[0])
    k.SetStdHandle(-12, handles[1])


# --- displaying a value -----------------------------------------------------------------

def display_item(value: Any) -> dict:
    """'value' as one output item, in its first usable format (see the module's docstring)."""
    type_name = type(value).__name__
    note = None
    figure = _figure_svg(value)
    if figure is not None:
        return {"type": "display", "mime": "image/svg+xml", "data": figure, "type_name": type_name}
    formats, failed = _formats(value)
    for mime in PREFERRED:
        data = formats.get(mime)
        if data is None:
            continue
        if mime == "text/html" and SCRIPTED.search(data):
            note = "Interactive output isn't shown: YmStudio shows static output only."
            continue
        if mime == "text/markdown":
            mime = "text/plain"  # shown as written: an editor doesn't render Markdown here
        item = {"type": "display", "mime": mime, "data": data, "type_name": type_name}
        if note or failed:
            item["note"] = " ".join(n for n in (note, failed) if n)
        return item
    item = {"type": "display", "mime": "text/plain", "data": plain(value), "type_name": type_name}
    if note or failed:
        item["note"] = " ".join(n for n in (note, failed) if n)
    return item


def _formats(value: Any) -> tuple[dict[str, str], Optional[str]]:
    """The formats 'value' offers (binary as base64), and a note if a display method raised."""
    out: dict[str, str] = {}
    failed: Optional[str] = None
    bundle = _call(value, "_repr_mimebundle_", include=None, exclude=None)
    if isinstance(bundle, Exception):
        failed = f"_repr_mimebundle_ raised {type(bundle).__name__}: {bundle}"
    elif bundle is not None:
        data = bundle[0] if isinstance(bundle, tuple) else bundle
        if isinstance(data, dict):
            for mime, v in data.items():
                text = _as_text(mime, v)
                if text is not None:
                    out.setdefault(mime, text)
    for mime, method in REPR_METHODS.items():
        if mime in out:
            continue
        v = _call(value, method)
        if isinstance(v, Exception):
            failed = failed or f"{method} raised {type(v).__name__}: {v}"
            continue
        if isinstance(v, tuple):  # (data, metadata)
            v = v[0]
        text = _as_text(mime, v)
        if text is not None:
            out[mime] = text
    return out, failed


def _call(value: Any, method: str, **kwargs):
    """value.method(**kwargs) if it's a callable on an instance; the exception if it raised."""
    if isinstance(value, type):
        return None  # a class has the methods, unbound
    fn = getattr(value, method, None)
    if not callable(fn):
        return None
    try:
        return fn(**kwargs)
    except Exception as exc:
        return exc


def _as_text(mime: str, v: Any) -> Optional[str]:
    if v is None:
        return None
    if mime in BINARY:
        if isinstance(v, (bytes, bytearray)):
            return base64.b64encode(bytes(v)).decode("ascii")
        if isinstance(v, str):
            return v.strip()  # already base64, as IPython's convention has it
        return None
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).decode("utf-8", errors="replace")
    if isinstance(v, str):
        return v
    return None


def _figure_svg(value: Any) -> Optional[str]:
    """A matplotlib Figure's SVG (the one `_matplotfig` prints), or None."""
    module = sys.modules.get("matplotlib.figure")
    if module is None or not isinstance(value, module.Figure):
        return None
    from .blocks.matplotfig_block import figure_svg

    try:
        return figure_svg(value).decode("utf-8")
    except Exception:
        return None


def plain(value: Any) -> str:
    """The text/plain form: rich's pretty repr (bounded), or repr."""
    try:
        from rich.pretty import pretty_repr

        text = pretty_repr(value, max_width=100, max_length=200, max_string=5000, max_depth=8)
    except Exception:
        try:
            text = repr(value)
        except Exception as exc:
            return f"<repr failed: {type(exc).__name__}: {exc}>"
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n… cut"
    return text


def _too_big(item: dict, why: str) -> dict:
    return {"type": "display", "mime": "text/plain", "data": f"<{item.get('type_name', 'value')}>",
            "type_name": item.get("type_name"), "note": f"Not shown: {why}."}


def _head(text: str, chars: int, lines: int) -> str:
    text = text[: max(chars, 0)]
    if lines >= 0 and text.count("\n") > lines:
        text = "\n".join(text.split("\n")[: max(lines, 0)]) + "\n"
    return text


def error_text(exc: BaseException) -> str:
    """The short traceback ymprint shows for an error, as plain text."""
    try:
        from rich.console import Console

        from .cli.error_display import format_authoring_error
        from .errors import YmprintAuthoringError

        if isinstance(exc, YmprintAuthoringError):
            out = io.StringIO()
            Console(file=out, width=100, color_system=None, force_terminal=False).print(format_authoring_error(exc))
            return out.getvalue().rstrip()
    except Exception:
        pass
    return f"{type(exc).__name__}: {exc}"
