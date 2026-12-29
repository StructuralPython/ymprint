"""The part of live mode that renders: no terminal, no viewer.

A :class:`LiveSession` renders one document again and again, keeping track of
the files to watch (the source, its config layers, extra ``watch`` files and the
files the last render read) and of the local preview copy used once the
destination is found locked. Each render returns a :class:`LiveResult`.

``ym live`` draws a terminal panel over a session and opens the PDF in Okular;
``ym daemon`` drives sessions from JSON messages for an editor. Both stay warm
between renders, so only the first render pays for Python's imports.
"""
from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Mapping, Optional

import platformdirs

from .config.pdf_postprocessing import DestinationLockedError, replace_destination, staging_path
from .project_path import project_modules, use_project_path

if TYPE_CHECKING:
    from .app import Ymprint
    from .render import RenderEvent


# A file's (mtime, size), or None when it does not exist.
FileState = Optional[tuple[float, int]]

# Seconds to keep retrying when saving the preview to a locked destination.
PUBLISH_LOCK_TIMEOUT = 10.0


class FileWatcher:
    """
    Reports when a file changes. A change is only reported once the file has
    stopped changing for one more poll, so a file that is still being written
    (a design tool saving a PDF in several chunks) is not read half-written.
    """

    def __init__(self, path: Path):
        self.path = path
        self._state: FileState = self._read_state()
        # The state seen on the last poll while waiting for the file to settle,
        # wrapped in a tuple since a deleted file's state is None.
        self._pending: Optional[tuple[FileState]] = None

    def __repr__(self):
        return str(self.path.resolve())

    def _read_state(self) -> FileState:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return None
        return (st.st_mtime, st.st_size)

    def changed(self) -> bool:
        state = self._read_state()
        if state == self._state:
            self._pending = None
            return False
        if self._pending is not None and state == self._pending[0]:
            self._state = state
            self._pending = None
            return True
        # Changed since the last poll: wait for it to settle.
        self._pending = (state,)
        return False

    def sync(self) -> None:
        """Accept the file's current state as seen, without reporting a change."""
        self._state = self._read_state()
        self._pending = None


def preview_path(destination: Path) -> Path:
    """
    The local copy rendered to once `destination` is found locked. It is keyed
    by the destination's full path and keeps its file name for the viewer.
    """
    digest = hashlib.sha1(str(destination.resolve()).encode()).hexdigest()[:12]
    return Path(platformdirs.user_cache_dir("ymprint")) / "live" / digest / destination.name


@dataclass
class LiveResult:
    """
    The outcome of one render of a session.

    'pdf' is the file actually written: the destination, or the local preview
    copy while the destination is locked ('locked' is then True). 'error' is
    the exception of a failed render; the session keeps going after one.
    """

    source: Path
    destination: Path
    pdf: Path
    trigger: Optional[Path]
    seconds: float
    error: Optional[BaseException] = None
    locked: bool = False
    # The newly-opened file to show when the preview copy was started by this
    # render (a viewer showing the destination should switch to it).
    switched_to_preview: bool = False
    event: Optional["RenderEvent"] = None
    inputs: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def warnings(self) -> list[str]:
        return list(self.event.warnings) if self.event is not None else []


class LiveSession:
    """
    Renders 'source' with 'app' on demand and reports when its files change.

    Call :meth:`render` for a render (it never raises for a failed render: the
    error is in the result), :meth:`poll` to learn which watched file changed
    since the last call, and :meth:`close` at the end, which saves the local
    preview copy over the destination if one was used.
    """

    def __init__(
        self,
        app: "Ymprint",
        source: str | Path,
        destination: Optional[str | Path] = None,
        config_path: Optional[str | Path] = None,
        *,
        watch: Iterable[str | Path] = (),
        vars: Optional[Mapping] = None,
        params: Optional[Mapping] = None,
    ):
        self.app = app
        self.source = Path(source)
        self.destination = Path(destination) if destination else self.source.parent / f"{self.source.stem}.pdf"
        self.config_path = config_path
        self.vars = dict(vars or {})
        self.params = dict(params or {})
        # The source, its config layers and the 'watch' files are watched for the
        # whole session; the files a render read are replaced after each render.
        self.file_watchers = [FileWatcher(self.source)]
        layers = app.config_layers(self.source.resolve().parent, config_path)
        self.file_watchers.extend(FileWatcher(p) for p in layers if p.is_file())
        self.file_watchers.extend(FileWatcher(Path(p)) for p in watch)
        self.input_watchers: dict[Path, FileWatcher] = {}
        # The project's root (project_path.py), set at each render.
        self._root: Optional[Path] = None
        # Set once the destination is found locked; every later render goes here.
        self.preview: Optional[Path] = None
        self.preview_rendered = False

    @property
    def pdf(self) -> Path:
        """The file the next render writes: the destination or its preview copy."""
        return self.preview or self.destination

    def watchers(self) -> list[FileWatcher]:
        return [*self.file_watchers, *self.input_watchers.values()]

    def poll(self) -> list[Path]:
        """The watched files that changed (and settled) since the last poll."""
        # Poll every watcher, not just up to the first change, so each one
        # tracks whether its file has settled.
        return [w.path for w in self.watchers() if w.changed()]

    def _watch_inputs(self, event, *, failed: bool = False) -> None:
        # The files the document read (its data, images and background PDFs) are
        # watched too, so editing one re-renders the document. A successful render
        # replaces them; a failed one only adds, so a file that might fix the
        # failure stays watched.
        fixed = {w.path.resolve() for w in self.file_watchers}
        # The project's modules the render imported: editing one re-renders, and imports it again.
        modules = project_modules(self._root) if self._root else set()
        paths = sorted(p for p in set(event.inputs) | modules if p not in fixed)
        if not failed:
            for path in set(self.input_watchers) - set(paths):
                del self.input_watchers[path]
        for path in paths:
            if path not in self.input_watchers:
                self.input_watchers[path] = FileWatcher(path)

    def _render(self, trigger: Optional[Path], text: Optional[str] = None) -> tuple["RenderEvent", bool]:
        switched = False
        try:
            event = self.app.render(
                self.source, self.destination, self.config_path,
                trigger=trigger, mode="live", output=self.preview, vars=self.vars, params=self.params, text=text,
            )
        except DestinationLockedError:
            if self.preview is not None:
                raise
            self.preview = preview_path(self.destination)
            self.preview.parent.mkdir(parents=True, exist_ok=True)
            switched = True
            event = self.app.render(
                self.source, self.destination, self.config_path,
                trigger=trigger, mode="live", output=self.preview, vars=self.vars, params=self.params, text=text,
            )
        return event, switched

    def render(self, trigger: Optional[Path] = None, *, text: Optional[str] = None) -> LiveResult:
        """
        Render once; a failure is reported in the result, not raised. 'text' is
        the document's text to render in place of the file (an editor's
        unsaved changes).
        """
        started = time.perf_counter()
        event = None
        error: Optional[BaseException] = None
        switched = False
        try:
            self._root = use_project_path(self.source)
            event, switched = self._render(trigger, text)
            self._watch_inputs(event)
            if self.preview is not None:
                self.preview_rendered = True
        except Exception as exc:
            # Authoring errors, failed hooks and anything else (e.g. an unwritable
            # destination) are reported, not fatal: the next render tries again.
            error = exc
            failed_event = getattr(exc, "render_event", None)
            if failed_event is not None:
                self._watch_inputs(failed_event, failed=True)
                # Kept: what the render learnt before it failed (e.g. the page).
                event = failed_event
        finally:
            # Ignore changes the hooks made to watched files so they do not
            # retrigger a render in an endless loop.
            for watcher in self.watchers():
                watcher.sync()
        return LiveResult(
            source=self.source,
            destination=self.destination,
            pdf=self.pdf,
            trigger=trigger,
            seconds=time.perf_counter() - started,
            error=error,
            locked=self.preview is not None,
            switched_to_preview=switched,
            event=event,
            inputs=sorted(self.input_watchers),
        )

    def close(self) -> Optional[str]:
        """
        End the session. If the local preview copy was used, save it over the
        destination; return a message saying why that failed, or None.
        """
        if not (self.preview is not None and self.preview_rendered):
            return None
        staged = staging_path(self.destination)
        try:
            shutil.copyfile(self.preview, staged)
            replace_destination(staged, self.destination, timeout=PUBLISH_LOCK_TIMEOUT)
        except OSError as exc:
            return (
                f"Could not save {self.destination}: {exc}\n"
                f"The latest PDF is at {self.preview}; copy it there by hand."
            )
        self.preview_rendered = False
        return None


def select_parameter_set(
    app: "Ymprint",
    source: Path,
    config_path: Optional[str | Path],
    only: Mapping,
    destination: Optional[str | Path],
) -> tuple[dict, Optional[Path]]:
    """
    The parameters of the one parameter set of `source` that `only` selects,
    and the destination to render it to (its ``output`` unless `destination`
    is given). Raises ValueError (or an authoring error) unless exactly one
    set matches.
    """
    selected = app.instances(source, config_path, only=only) if source.exists() else []
    if len(selected) != 1:
        raise ValueError(
            f"--only must select exactly one parameter set of {source.name}; "
            f"it matches {len(selected)}."
        )
    if destination is None:
        destination = selected[0].destination
        destination.parent.mkdir(parents=True, exist_ok=True)
    return dict(selected[0].params), Path(destination)
