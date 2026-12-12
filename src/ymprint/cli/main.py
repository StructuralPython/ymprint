from typing import TYPE_CHECKING, Optional, Annotated
from pathlib import Path
from .error_display import format_authoring_error
from ..config.pdf_postprocessing import DestinationLockedError
from ..errors import YmprintAuthoringError
from ..fanout import RenderUsageError, parse_assignments
from ..render import RenderCallbackError
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
import typer
from typer import Typer

from .live import format_callback_error, format_render_error, run_live

if TYPE_CHECKING:
    from ..app import Ymprint


def build_cli(ym_app: "Ymprint") -> Typer:
    """
    Returns a Typer app with `convert`, `live`, `build`, `graph` and `schema` commands that render with
    'ym_app' (its blocks, hooks and config). Applications can add their own
    commands to the returned Typer.
    """
    cli = Typer(name=ym_app.name, no_args_is_help=True)

    def show_version(value: bool):
        if value:
            from .. import __version__
            name = ym_app.name
            typer.echo(f"ymprint {__version__}" if name == "ym" else f"{name} (ymprint {__version__})")
            raise typer.Exit()

    @cli.callback()
    def main(
        version: Annotated[Optional[bool], typer.Option(
            "--version", callback=show_version, is_eager=True,
            help="Show the ymprint version and exit.",
        )] = None,
    ):
        pass

    @cli.command(
        name='convert',
        short_help="Convert will render a single YAML file to a PDF file.",
        no_args_is_help=True
    )
    def convert(
        src: Annotated[str, typer.Argument(
            help="Path to YAML source file to be converted to PDF."
        )],
        dest: Annotated[str | None, typer.Option(
            help='File path of the PDF to be created. If not provided the destination file name will match the source file name.'
        )] = None,
        config_dir: Annotated[str | None, typer.Option(
            help=
                "Path to specific config directory to use. "
                "Config directory must have an *.ymprint.yml file in it. "
                "It is layered over any *.ymprint.yml found by searching the source file's parent directories. "
                "If no config file is found, the default config is used."
            )] = None,
        var: Annotated[Optional[list[str]], typer.Option(
            "--var",
            help="Set a variable, NAME=VALUE (repeatable). Renders once with these values, "
                 "ignoring the document's parameter sets.",
        )] = None,
        only: Annotated[Optional[list[str]], typer.Option(
            "--only",
            help="Render only the parameter sets with NAME=VALUE (repeatable).",
        )] = None,
    ):
        """
        Render a YAML source file to PDF.

        Writes the PDF next to the source file (or to DEST if given) and exits.
        A document with a `_render` entry in the project config is rendered as
        it says: once per parameter set, to its `output`. Errors in the
        authored document are reported without a traceback.
        """
        console = Console()
        try:
            variables = parse_assignments(var, "--var")
            selection = parse_assignments(only, "--only")
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=2)

        try:
            if variables:
                # Explicit values: one render, whatever the document's `_render` entry says.
                events = [ym_app.render(src, dest, config_dir, mode="convert", vars=variables)]
                failures, written, notes = [], [], []
            else:
                run = ym_app.render_all(src, config_dir, destination=dest, only=selection, mode="convert")
                events, failures, written, notes = run.results, run.failures, run.written, run.notes
        except RenderUsageError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=2)
        except (YmprintAuthoringError, RenderCallbackError, DestinationLockedError) as exc:
            print_render_error(console, ym_app.name, exc)
            raise typer.Exit(code=1)

        for event in events:
            console.print(
                f"✍️ .... 📝 ... PDF created: {event.destination.resolve()}"
            )
        for event in events:
            for warning in event.warnings:
                console.print(f"[yellow]⚠ {warning}[/yellow]")
        for path in written:
            console.print(f"📤 Exports written: {path}")
        for note in notes:
            console.print(f"[yellow]{note}[/yellow]")
        for failure in failures:
            print_render_error(console, ym_app.name, failure.error, label=failure.instance.key)
        if failures:
            console.print(
                f"[red]Rendered {len(events)} of {len(events) + len(failures)}. Failed:[/red]\n"
                + "\n".join(f"[red]  ✗ {failure.describe()}[/red]" for failure in failures)
            )
            raise typer.Exit(code=1)
        if not events:
            console.print(f"[red]No parameter set of {src} matches --only {' '.join(only or [])}.[/red]")
            raise typer.Exit(code=1)

    @cli.command(
        name='live',
        short_help='Live mode renders your PDF file and opens it with Okular. Any changes are hot-reloaded. If the source file does not exist, you can create a starter document to begin authoring.',
        no_args_is_help=True
    )
    def live(
        src: Annotated[str, typer.Argument(
            help="YAML file to render and watch. If it does not exist, live mode offers to create a starter document at that path."
        )],
        dest: Annotated[Optional[str], typer.Option(
            help="File path of output PDF file. If not provided file name and path of source file will be used (with .pdf extension)."
        )] = None,
        config_file: Annotated[Optional[str], typer.Option(
            help="Location of optional document config *.ymprint.yml file"
        )] = None,
        var: Annotated[Optional[list[str]], typer.Option(
            "--var", help="Set a variable, NAME=VALUE (repeatable).",
        )] = None,
        only: Annotated[Optional[list[str]], typer.Option(
            "--only",
            help="Preview one parameter set of a document rendered per parameter set, NAME=VALUE (repeatable).",
        )] = None,
        viewer: Annotated[bool, typer.Option(
            "--viewer/--no-viewer",
            help="Open the PDF in Okular. With --no-viewer, open it in any viewer that reloads by itself.",
        )] = True,
    ):
        """
        Render SRC to a PDF, open it in Okular, and hot-reload on every save.

        Live mode watches the source file (and its config files) and rebuilds the
        PDF whenever they change. If SRC does not exist, you'll be prompted to
        create a minimal starter document at that path and drop straight into
        live editing. Press Ctrl+C to stop.

        A document rendered per parameter set previews its `_vars` defaults,
        or the set chosen with --only.
        """
        try:
            variables = parse_assignments(var, "--var")
            selection = parse_assignments(only, "--only")
        except ValueError as exc:
            Console().print(f"[red]{exc}[/red]")
            raise typer.Exit(code=2)
        exit_code = run_live(ym_app, src, dest, config_file, vars=variables, only=selection, viewer=viewer)
        if exit_code:
            raise typer.Exit(code=exit_code)

    @cli.command(
        name='daemon',
        short_help="Render on request for an editor, speaking JSON lines on stdin and stdout.",
    )
    def daemon(
        src: Annotated[Optional[str], typer.Argument(
            help="A document to render straight away (more can be requested later)."
        )] = None,
        dest: Annotated[Optional[str], typer.Option(help="Output PDF path for SRC.")] = None,
        config_file: Annotated[Optional[str], typer.Option(
            help="Location of optional document config *.ymprint.yml file, for SRC."
        )] = None,
        var: Annotated[Optional[list[str]], typer.Option(
            "--var", help="Set a variable for SRC, NAME=VALUE (repeatable).",
        )] = None,
        only: Annotated[Optional[list[str]], typer.Option(
            "--only", help="Render one parameter set of SRC, NAME=VALUE (repeatable).",
        )] = None,
        watch: Annotated[bool, typer.Option(
            "--watch/--no-watch",
            help="Also re-render a document when it, its config or the files it reads change.",
        )] = True,
    ):
        """
        Live mode for editors: keep the app loaded and render on request.

        Reads one JSON request per line on stdin ({"cmd": "render", "source":
        "note.yml"}) and writes one JSON event per line on stdout ("ready",
        "rendering", "rendered" with the PDF's path or the error). Only the
        first render pays for loading Python's libraries. Ends when stdin
        closes. See the CLI reference for the whole protocol.
        """
        from .daemon import run_daemon

        try:
            variables = parse_assignments(var, "--var")
            selection = parse_assignments(only, "--only")
        except ValueError as exc:
            Console(stderr=True).print(f"[red]{exc}[/red]")
            raise typer.Exit(code=2)
        request = {"dest": dest, "config": config_file, "vars": variables, "only": selection}
        exit_code = run_daemon(ym_app, src, watch=watch, request=request)
        if exit_code:
            raise typer.Exit(code=exit_code)

    @cli.command(
        name='build',
        short_help="Build the project: every document and script, in dependency order, if stale.",
    )
    def build(
        targets: Annotated[Optional[list[str]], typer.Argument(
            help="Documents or scripts to build (with whatever they need). Default: the whole project."
        )] = None,
        all_: Annotated[bool, typer.Option("--all", help="Rebuild every step, stale or not.")] = False,
        dry_run: Annotated[bool, typer.Option(
            "--dry-run", help="Print what would be built and why, without building."
        )] = False,
        project: Annotated[Optional[str], typer.Option(
            help="A directory inside the project. Default: the current directory."
        )] = None,
    ):
        """
        Build the project in the nearest *.ymprint.yml above the current directory.

        Runs the documents in `_build.documents`, the producers named by `from:`
        in `_data`, and the documents with a `_render` entry, in dependency
        order, skipping the ones that are up to date. What each step reads is
        recorded on every build, so nothing else needs listing.
        A project's editor schema (`<app>.schema.json`), if it has one, is
        refreshed too.
        """
        from ..build import Build

        console = Console()
        try:
            runner = Build(
                ym_app, Path(project) if project else None,
                force=all_, dry_run=dry_run, report=lambda result: print_step(console, result),
            )
            summary = runner.run(targets or [])
        except YmprintAuthoringError as exc:
            print_render_error(console, ym_app.name, exc, command="build")
            raise typer.Exit(code=1)

        if not dry_run:
            _refresh_schema(console, runner.root)

        failed = [r for r in summary.results if r.status == "failed"]
        for result in failed:
            if result.error is not None:
                print_render_error(console, ym_app.name, result.error, label=result.step.id, command="build")
        planned, built = summary.count("planned"), summary.count("built")
        if dry_run:
            console.print(f"{planned} of {len(summary.results)} steps would be built." if planned else "Nothing to do: everything is up to date.")
        elif built or failed:
            colour = "red" if failed else "green"
            console.print(
                f"[{colour}]Built {built} of {len(summary.results)} steps in {summary.seconds:.1f} s"
                + (f"; {len(failed)} failed" if failed else "") + f"[/{colour}]"
            )
        else:
            console.print("Nothing to do: everything is up to date.")
        if failed:
            raise typer.Exit(code=1)

    def _refresh_schema(console: Console, root: Path) -> None:
        """Rewrites the project's editor schema, if it has one, so it matches the installed plugins."""
        from ..schema import schema_file, write_schema_file

        target = schema_file(ym_app, root)
        if not target.is_file():
            return
        try:
            if write_schema_file(ym_app, target):
                console.print(f"Updated {target.name} to match the installed blocks.")
        except Exception as exc:
            console.print(f"[yellow]Couldn't update {target.name}: {escape(str(exc))}[/yellow]")

    @cli.command(name='schema', short_help="Print a JSON Schema for this application's documents.")
    def schema(
        output: Annotated[Optional[str], typer.Option(
            "--output", "-o", help="Write the schema to this file instead of printing it."
        )] = None,
        sources: Annotated[bool, typer.Option(
            help="List each block and where its schema came from (on stderr)."
        )] = False,
    ):
        """
        Print a JSON Schema (draft 2020-12) for documents rendered by this
        application: its blocks, installed plugins' blocks and the front matter.
        Editors use it to check documents and suggest blocks and their fields.
        It is built from the environment it runs in, so regenerate it after
        installing or updating a plugin.
        """
        import json
        from ..schema import document_schema

        found: dict[str, str] = {}
        text = json.dumps(document_schema(ym_app, found), indent=2, ensure_ascii=False)
        if output:
            Path(output).write_text(text + "\n", encoding="utf-8")
            Console(stderr=True).print(f"Schema written: {Path(output).resolve()}")
        else:
            print(text)
        if sources:
            err = Console(stderr=True)
            for code, source in found.items():
                err.print(f"  {code:<18} {source}")

    @cli.command(name='graph', short_help="Print the project's dependency graph.")
    def graph(
        format: Annotated[str, typer.Option(help="text, dot (Graphviz) or mermaid.")] = "text",
        project: Annotated[Optional[str], typer.Option(
            help="A directory inside the project. Default: the current directory."
        )] = None,
    ):
        """
        Print the project's data sources and steps: who produces each source
        (from `from:`) and what each step read on its last build.
        """
        from ..build import Build, format_graph

        console = Console()
        try:
            text = format_graph(Build(ym_app, Path(project) if project else None), format)
        except (YmprintAuthoringError, ValueError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1)
        print(text)

    return cli


def print_step(console: Console, result) -> None:
    """Prints one line for a finished build step."""
    step, status = result.step, result.status
    why = f"  ({'; '.join(result.reasons)})" if result.reasons else ""
    detail = f"  {result.detail}" if result.detail else ""
    if status == "built":
        console.print(f"  [green]✓[/green] {step.id:<40} {result.seconds:6.2f} s{detail}{why}")
    elif status == "up-to-date":
        console.print(f"  [dim]· {step.id:<40}   up to date[/dim]")
    elif status == "planned":
        console.print(f"  [yellow]○[/yellow] {step.id:<40}   would build{why}")
    else:
        console.print(f"  [red]✗ {step.id:<40} failed[/red]{why}")
        for line in result.failures:
            console.print(f"      [red]{line}[/red]")


def print_render_error(
    console: Console, app_name: str, exc: BaseException, label: str = "", command: str = "convert"
) -> None:
    """Prints a failed render's error; 'label' names the parameter set or build step, if any."""
    where = f" ({label})" if label else ""
    if isinstance(exc, YmprintAuthoringError):
        # This is a problem in the author's document, not an ymprint crash. Make
        # that explicit and show the actionable, compact error.
        console.print(
            Panel(
                format_authoring_error(exc, again=f"run `{app_name} {command}` again"),
                title=f"[bold red]{app_name} {command}{where} — error in your document[/bold red]",
                subtitle="[dim]this is an error in the file you authored, not an ymprint bug[/dim]",
                border_style="red",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
    elif isinstance(exc, RenderCallbackError):
        console.print(
            Panel(
                format_callback_error(exc),
                title=f"[bold red]{app_name} {command}{where} — {exc.stage} hook failed[/bold red]",
                border_style="red",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
    elif isinstance(exc, DestinationLockedError):
        console.print(
            f"[red]Could not write {exc.path}: it is open in another program "
            f"(e.g. a PDF viewer or sync client). Close it or wait, then try again.[/red]"
        )
    else:
        console.print(Panel(format_render_error(exc), title=f"[bold red]{app_name} {command}{where} — render failed[/bold red]", border_style="red"))


def _default_cli() -> Typer:
    from ..app import default_app
    return default_app.cli()


app = _default_cli()
