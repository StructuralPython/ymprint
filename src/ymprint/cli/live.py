"""Live mode: render a document, show it in Okular, and hot-reload on every save.

``ym live`` and ``Ymprint.live`` are thin wrappers around :func:`run_live`. Every
refresh is an ``app.render(...)``, so the application's blocks and render hooks
apply in live mode exactly as they do for ``convert``.
"""
from __future__ import annotations

import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional

import platformdirs  # noqa: F401  (patched by the tests through this module)
import typer
from rich import box
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text
from rich.traceback import Traceback

from ..errors import YmprintAuthoringError
from ..live_session import FileWatcher, LiveResult, LiveSession, preview_path, select_parameter_set  # noqa: F401
from ..render import RenderCallbackError
from .error_display import format_authoring_error
from .okular import ensure_okular
from .throbber import FPS, ThrobberState

if TYPE_CHECKING:
    from ..app import Ymprint


def format_callback_error(exc: RenderCallbackError) -> RenderableType:
    original = exc.original
    headline = Text()
    name = getattr(exc.callback, "__qualname__", repr(exc.callback))
    headline.append(f"✗ {exc.stage} hook {name} failed\n", style="bold red")
    headline.append(f"{type(original).__name__}: {original}", style="red")
    trace = Traceback.from_exception(
        type(original), original, original.__traceback__, max_frames=3
    )
    return Group(headline, Text(), trace)


def format_render_error(exc: Exception) -> RenderableType:
    headline = Text()
    headline.append("✗ Render failed\n", style="bold red")
    headline.append(f"{type(exc).__name__}: {exc}", style="red")
    trace = Traceback.from_exception(type(exc), exc, exc.__traceback__, max_frames=3)
    return Group(headline, Text(), trace)


def format_error(exc: BaseException) -> RenderableType:
    """The terminal panel's account of a failed render."""
    if isinstance(exc, YmprintAuthoringError):
        return format_authoring_error(exc)
    if isinstance(exc, RenderCallbackError):
        return format_callback_error(exc)
    return format_render_error(exc)


def build_live_panel(
    state: ThrobberState,
    watchers: list[FileWatcher],
    lower: RenderableType,
    border_style: str,
    inputs: Iterable[FileWatcher] = (),
) -> Panel:
    """
    Assemble the two-part live panel: watch list + throbber over a status area.
    'inputs' are the files the last render read (data, images, backgrounds).
    """
    header = Text()
    header.append("👁  ", style="bold")
    header.append("YMPrint live", style="bold cyan")
    header.append("  ·  hot-reloading", style="dim")

    files = Text()
    for watcher in watchers:
        files.append("   • ", style="dim")
        files.append(f"{watcher.path.name}\n", style="cyan")
    files.append("     ", style="dim")
    files.append(str(watchers[0].path.resolve().parent), style="dim")
    inputs = list(inputs)
    if inputs:
        files.append("\n   inputs\n", style="dim")
        for watcher in inputs:
            files.append("   • ", style="dim")
            files.append(f"{watcher.path.name}\n", style="cyan dim")
        files.rstrip()

    upper = Group(header, Text(), files, Text(), state.render())
    body = Group(upper, Rule(style=border_style), lower)

    return Panel(
        body,
        title="[bold]✨ ymprint ✨[/bold]",
        subtitle="[dim]Ctrl+C to quit[/dim]",
        border_style=border_style,
        box=box.ROUNDED,
        padding=(1, 2),
    )


def _initialize_document(source: Path, starter_document: str, console: Console) -> bool:
    """
    Offer to create a starter document at `source` when it does not exist.

    Returns True if a document now exists at `source` (it was created), False if
    the user declined.
    """
    console.print(
        f"[yellow]The document [bold]{source}[/bold] does not exist yet.[/yellow]"
    )
    if not typer.confirm(f"Create a new starter document at {source}?", default=True):
        return False
    try:
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(starter_document.format(title=source.stem or "Untitled document"))
    except OSError as exc:
        console.print(f"[red]Could not create {source}: {exc}[/red]")
        return False
    console.print(f"[green]Created {source}.[/green]")
    return True


def run_live(
    app: "Ymprint",
    source: str | Path,
    destination: Optional[str | Path] = None,
    config_path: Optional[str | Path] = None,
    *,
    watch: Iterable[str | Path] = (),
    console: Optional[Console] = None,
    vars: Optional[dict] = None,
    only: Optional[dict] = None,
    viewer: bool = True,
) -> int:
    """
    Render `source` with `app`, open it in Okular, and hot-reload on every change.

    Blocks until Ctrl+C and returns a process exit code (0 on a normal exit).

    Live mode is three parts: a :class:`~ymprint.live_session.LiveSession` that
    renders and watches, the terminal panel drawn here, and the viewer launch
    (skipped with ``viewer=False``, for a viewer of your own choosing that
    reloads the PDF by itself).

    Args:
        app: The Ymprint application whose blocks, hooks and config are used.
        source: YAML document to render and watch. If it does not exist, the
            user is offered the app's starter document at that path.
        destination: Output PDF. Defaults to `source` with a ``.pdf`` suffix.
        config_path: An explicit config file or directory, layered over the app's
            config and any ``*.ymprint.yml`` found next to the source.
        watch: Extra files whose changes should also trigger a re-render, e.g.
            the inputs a ``before_render`` hook reads.
        vars: Variables layered over the document's ``_vars``.
        only: Select one parameter set of a document rendered per parameter
            set (e.g. ``{"member_name": "B02"}``): live mode renders that set,
            to its ``output`` unless `destination` is given.
        console: Rich console to draw on. Defaults to a new ``Console()``.
        viewer: Open the PDF in Okular. Default True.

    Files changed by the hooks themselves (for instance, a ``before_render``
    that regenerates the source document) do not trigger another render.

    If `destination` stays locked by another program (e.g. a sync client on a
    shared drive), live mode switches to rendering a local preview copy, opens
    it in a new viewer, and saves it over `destination` when the session ends.
    """
    source = Path(source)
    console = console or Console()
    vars = dict(vars or {})
    params: dict = {}
    if only:
        try:
            params, destination = select_parameter_set(app, source, config_path, only, destination)
        except (ValueError, YmprintAuthoringError) as exc:
            console.print(f"[red]{exc}[/red]")
            return 2
        vars = {**params, **vars}

    # Live mode can bootstrap a new document: if the source does not exist yet,
    # offer to create a starter file so the user can begin editing immediately.
    if not source.exists():
        if not _initialize_document(source, app.starter_document, console):
            console.print("[dim]No document to render. Exiting.[/dim]")
            return 0

    session = LiveSession(app, source, destination, config_path, watch=watch, vars=vars, params=params)

    # Okular displays and hot-reloads the PDF. Make sure it is available,
    # offering a platform-specific install if it is missing.
    okular_cmd = None
    if viewer:
        okular_cmd = ensure_okular(console)
        if okular_cmd is None:
            return 1

    state = ThrobberState()
    frame_time = 1.0 / FPS
    viewer_opened = False

    def open_viewer(path: Path) -> None:
        nonlocal viewer_opened
        if okular_cmd is None:
            return
        subprocess.Popen(
            [*okular_cmd, str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        viewer_opened = True

    def render(trigger: Optional[Path] = None) -> tuple[RenderableType, str]:
        """Attempt a render; return the (lower panel, border colour) to show."""
        result = session.render(trigger)
        if result.switched_to_preview and viewer_opened:
            open_viewer(result.pdf)
        if result.error is not None:
            state.trigger_error_explosion()
            return format_error(result.error), "red"
        names = ", ".join(w.path.name for w in session.file_watchers)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status = Text(f"✓ Reloaded {names} at {stamp}", style="green")
        if result.locked:
            status.append(
                f"\n⚠ {session.destination.name} is locked by another program (e.g. a sync client).\n"
                f"  Previewing a local copy; it is saved to the destination when live mode ends.",
                style="yellow",
            )
        elif not viewer:
            status.append(f"\n  {result.pdf}", style="dim")
        return status, "green"

    def panel(lower: RenderableType, border: str) -> Panel:
        return build_live_panel(state, session.file_watchers, lower, border, session.input_watchers.values())

    exit_code = 0
    try:
        # Initial render before opening the viewer.
        lower, border = render()
        open_viewer(session.pdf)

        with Live(panel(lower, border), console=console, refresh_per_second=FPS, transient=False) as live:
            try:
                while True:
                    t0 = time.monotonic()
                    changes = session.poll()
                    if changes:
                        # A save clears any prior error immediately and shows the
                        # reload in progress before we attempt it.
                        state.trigger_explosion()
                        live.update(panel(Text(f"⟳ reloading ({changes[0].name}) …", style="yellow"), "yellow"))
                        lower, border = render(changes[0])

                    state.advance()
                    live.update(panel(lower, border))

                    elapsed = time.monotonic() - t0
                    time.sleep(max(0.0, frame_time - elapsed))

            except KeyboardInterrupt:
                console.print("\n[dim]Live mode ended.[/dim]\n")
    finally:
        # Also runs if the session crashes, so the latest render is not stranded
        # in the local preview.
        locked_preview = session.preview_rendered
        problem = session.close()
        if problem:
            console.print(f"[red]{problem}[/red]")
            exit_code = 1
        elif locked_preview:
            console.print(f"[green]Saved {session.destination}.[/green]")
    return exit_code
