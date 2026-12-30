from typing import TYPE_CHECKING, Optional, Annotated
from pathlib import Path
from .error_display import format_authoring_error
from ..config.pdf_postprocessing import DestinationLockedError
from ..errors import YmprintAuthoringError
from ..fanout import RenderUsageError, parse_assignments
from ..project_path import use_project_path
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
    Returns a Typer app with `convert`, `live`, `build`, `graph`, `schema` and `partial` commands that render with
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
        strict_fonts: Annotated[bool, typer.Option(
            "--strict-fonts", help="Stop with an error when a font can't be found, rather than drawing it in DejaVuSans.",
        )] = False,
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
        _strict_fonts(strict_fonts)

        try:
            # A module at the project's root is importable, as in live mode and the build.
            use_project_path(Path(src))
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
        strict_fonts: Annotated[bool, typer.Option(
            "--strict-fonts", help="Stop with an error when a font can't be found, rather than drawing it in DejaVuSans.",
        )] = False,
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
        _strict_fonts(strict_fonts)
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
        project: Annotated[Optional[str], typer.Option(
            help="A directory inside a project: add its blocks made from partials (`_blocks`), its partials, so `_include` suggests their `with:` parameters, and its own fonts."
        )] = None,
    ):
        """
        Print a JSON Schema (draft 2020-12) for documents rendered by this
        application: its blocks, installed plugins' blocks and the front matter.
        Editors use it to check documents and suggest blocks and their fields.
        It is built from the environment it runs in, so regenerate it after
        installing or updating a plugin.
        """
        import json
        from ..fonts import project_font_dirs, schema_font_names
        from ..schema import document_schema, project_partials

        found: dict[str, str] = {}
        from ..partial_blocks import project_blocks

        partials = project_partials(Path(project)) if project else None
        fonts = schema_font_names(project_font_dirs(ym_app, Path(project))) if project else None
        blocks = project_blocks(Path(project)) if project else None
        text = json.dumps(document_schema(ym_app, found, partials, fonts=fonts, blocks=blocks), indent=2, ensure_ascii=False)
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

    @cli.command(name='fonts', short_help="List the fonts documents can name, or find one.")
    def fonts(
        query: Annotated[Optional[str], typer.Argument(
            help="Part of a font family's name (case, spaces and hyphens ignored). Leave out to list them all.",
            show_default=False,
        )] = None,
        show_all: Annotated[bool, typer.Option("--all", help="Also list fonts ymprint can't use, and why.")] = False,
        as_json: Annotated[bool, typer.Option("--json", help="Print JSON, for editors and scripts.")] = False,
    ):
        """
        List the font families a document can name in `_style`, `_tablestyle`
        or `<font name="…">`, in the order ymprint looks for them: this
        project's fonts (its `fonts/` folder and `_style: fonts: dirs:`), the
        fonts bundled with ymprint, the standard PDF fonts, then the fonts
        installed on this computer. Shows each family's faces and file format
        (TrueType, or OpenType with PostScript outlines, which ymprint converts).
        """
        import json
        from ..fonts import list_fonts, project_font_dirs

        console = Console()
        dirs = project_font_dirs(ym_app, Path.cwd())
        entries, suggestions = list_fonts(query, dirs, include_unusable=show_all)
        if as_json:
            print(json.dumps({"fonts": entries, "suggestions": suggestions}, indent=2, ensure_ascii=False))
            return
        if not entries:
            message = f"No font family matches {query!r}." if query else "No fonts found."
            if suggestions:
                message += " Similar: " + ", ".join(suggestions) + "."
            console.print(f"[yellow]{escape(message)}[/yellow]")
            raise typer.Exit(code=1)
        _print_fonts(console, entries)

    @cli.command(name='partial', short_help="Show what a partial takes and gives, or list the project's partials.")
    def partial(
        name: Annotated[Optional[str], typer.Argument(
            help="A partial's `_data` name, or its file. Leave out to list the partials.",
            show_default=False,
        )] = None,
        doc: Annotated[Optional[str], typer.Option(
            help="Find the name as this document's `_include` would (its own `_data`, then its project's)."
        )] = None,
        as_json: Annotated[bool, typer.Option("--json", help="Print JSON, for editors and scripts.")] = False,
    ):
        """
        Read a partial without running it: its parameters (`_vars`, with their
        defaults and the comments that describe them), the names it needs from
        `with:` or from the document, and the names it creates (what a
        `namespace` include gives). With no name, list the partials in the
        project's (or --doc's) `_data`.
        """
        import json
        from ..partials import catalog_for, describe, partials_in

        console = Console()
        document = Path(doc).resolve() if doc else None
        try:
            catalog = catalog_for(document or Path.cwd(), document)
            available = partials_in(catalog)
            if name is None:
                infos = {}
                for n, file in available.items():
                    try:
                        infos[n] = describe(file, known=catalog.names())
                    except YmprintAuthoringError as exc:
                        infos[n] = exc
                _print_partials(console, infos, as_json)
                return
            file = Path(name)
            if name in catalog and catalog.sources[name].path is not None:
                file = catalog.sources[name].path
            elif not file.is_file():
                listed = ", ".join(available) or "none"
                raise typer.BadParameter(
                    f"{name!r} is neither a `_data` name of {'the document' if doc else 'this project'} "
                    f"nor a file. Partials here: {listed}.",
                    param_hint="NAME",
                )
            info = describe(file, known=catalog.names())
        except YmprintAuthoringError as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            raise typer.Exit(code=1)
        if as_json:
            print(json.dumps(info.to_dict(), indent=2, ensure_ascii=False))
        else:
            _print_partial(console, name, info)

    return cli


def _strict_fonts(strict: bool) -> None:
    """--strict-fonts: a font that can't be found stops the render (for this process)."""
    if strict:
        import os

        os.environ["YMPRINT_STRICT_FONTS"] = "1"


def _print_fonts(console: Console, entries: list[dict]) -> None:
    """Font families as a table: faces, where they are, their format, and whether ymprint can use them."""
    from rich.table import Table

    table = Table(box=None, pad_edge=False, header_style="bold")
    for column in ("Family", "Faces", "Source", "Format", "Use"):
        table.add_column(column)
    for e in entries:
        faces = e["faces"]
        shown = ", ".join(faces[:6]) + (f", +{len(faces) - 6} more" if len(faces) > 6 else "")
        if e["usable"]:
            use = "[green]✓[/green]" + (f" [dim]{escape('; '.join(e['notes']))}[/dim]" if e["notes"] else "")
        else:
            use = f"[red]✗[/red] [dim]{escape(e['problem'] or '')}[/dim]"
        table.add_row(escape(e["family"]), escape(shown), e["source"], escape(e["format"]), use)
    console.print(table)


def _print_partials(console: Console, infos: dict, as_json: bool) -> None:
    """Lists partials by name, with the first sentence of what each is."""
    import json

    if as_json:
        print(json.dumps({
            n: ({"error": str(i)} if isinstance(i, Exception) else i.to_dict()) for n, i in infos.items()
        }, indent=2, ensure_ascii=False))
        return
    if not infos:
        console.print("No partials in this project's `_data`.")
        return
    width = max(len(n) for n in infos)
    for n, info in infos.items():
        if isinstance(info, Exception):
            console.print(f"  [bold]{n:<{width}}[/bold]  [red]{escape(str(info))}[/red]")
            continue
        params = ", ".join(p.name for p in info.params)
        about = escape(info.about or info.path.name)
        console.print(f"  [bold]{n:<{width}}[/bold]  {about}" + (f"  [dim]({escape(params)})[/dim]" if params else ""))


def _print_partial(console: Console, name: str, info) -> None:
    """What a partial takes and gives, for reading in a terminal."""
    import json

    console.print(f"[bold]{escape(name)}[/bold]  [dim]{escape(str(info.path))}[/dim]")
    if info.about:
        console.print(f"  {escape(info.about)}")

    def rows(title: str, items: list[tuple[str, str, str]]) -> None:
        if not items:
            return
        console.print(f"\n  [bold]{title}[/bold]")
        w1 = max(len(a) for a, _, _ in items)
        w2 = max(len(b) for _, b, _ in items)
        for a, b, c in items:
            console.print(f"    {escape(a):<{w1}}  {escape(b):<{w2}}  [dim]{escape(c)}[/dim]".rstrip())

    rows("Parameters (with:)", [
        (p.name, json.dumps(p.default, ensure_ascii=False), p.note or "") for p in info.params
    ])
    rows("Needs (give it in with:, or set it in the document first)", [(u.name, "", f"in {u.where}") for u in info.needs])
    if info.creates:
        console.print("\n  [bold]Creates[/bold] (a namespace include puts these under its name)")
        console.print(f"    {escape(', '.join(u.name for u in info.creates))}")
    for title, items in (("Headings", info.headings), ("Includes", info.includes), ("Its own data", info.data)):
        if items:
            console.print(f"\n  [bold]{title}[/bold]: {escape(', '.join(items))}")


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
