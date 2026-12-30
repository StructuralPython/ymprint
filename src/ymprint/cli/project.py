"""
`ymproj`: start a project and keep its config up to date.

    ymproj init                       # choose a folder; writes <folder>.ymprint.yml
    ymproj add 3-analysis/frame.py --from frame
    ymproj add 6-documentation/report.yml --notes --edit
    ymproj list
    ymproj remove 6-documentation/old.yml --delete
    ymproj edit

The logic is in ymprint.scaffold; this module asks and prints. An application
gets the same commands, with its own hooks and starter document, from
`app.project_cli()`.
"""
from __future__ import annotations

import os
import pathlib
import re
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING, Annotated, Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from typer import Typer

from ..errors import YmprintAuthoringError
from ..scaffold import (
    DOCUMENT_SUFFIXES,
    ExistingProjectError,
    project_cli_name,
    ProjectConfig,
    ScaffoldError,
    absolute,
    add_file,
    add_to_gitignore,
    apply_schema,
    plan_schema,
    eligible_files,
    find_project_config,
    folder_choice,
    gitignore_needed,
    start_project,
    is_home,
    list_project,
    other_configs,
    remove_file,
    rename_file,
    rename_folder,
)
from .live import run_live
from .okular import is_okular_installed

if TYPE_CHECKING:
    from ..app import Ymprint


def _console() -> Console:
    return Console(highlight=False, soft_wrap=True)


def _fail(console: Console, message: str, code: int = 1) -> None:
    console.print(f"[red]{escape(message)}[/red]")
    raise typer.Exit(code=code)


def choose_folder(console: Console, start: pathlib.Path, question: str) -> pathlib.Path:
    """Asks which of 'start' and its parents (up to the git root or home) the project config goes in."""
    choice = folder_choice(start)
    if len(choice.folders) == 1:
        folder = choice.folders[0]
        # The home folder gets its own, sterner question in create_project.
        if not is_home(folder) and not typer.confirm(f"Start the project in {folder}?", default=True):
            raise typer.Exit(code=1)
        return folder
    console.print(question)
    for i, folder in enumerate(choice.folders, start=1):
        console.print(f"  [bold]{i}[/bold]  {escape(choice.label(folder))}")
    while True:
        answer = typer.prompt("Folder", default=str(choice.default + 1))
        if answer.isdigit() and 1 <= int(answer) <= len(choice.folders):
            return choice.folders[int(answer) - 1]
        console.print(f"[yellow]Choose a number from 1 to {len(choice.folders)}.[/yellow]")


def create_project(
    console: Console, folder: pathlib.Path, name: Optional[str], template: Optional[pathlib.Path] = None
) -> pathlib.Path:
    """Writes the project config in 'folder' (from 'template', if given), then offers to ignore the build folder in git."""
    if is_home(folder):
        console.print(
            "[yellow]That is your home folder: the project would contain everything under it, "
            "and no other project could be started anywhere in it.[/yellow]"
        )
        if not typer.confirm("Start a project in your home folder anyway?", default=False):
            raise typer.Exit(code=1)
    try:
        started = start_project(folder, name, template=template)
    except (ScaffoldError, OSError) as exc:
        _fail(console, str(exc))
    config = started.config
    console.print(f"[green]Created the project config {escape(str(config))}.[/green]")
    if started.copied:
        console.print(f"From the project template: {escape(', '.join(started.copied))}.")
    if started.kept:
        console.print(f"[yellow]Kept as they were (the project template has its own): {escape(', '.join(started.kept))}.[/yellow]")
    gitignore = gitignore_needed(config.parent)
    if gitignore is not None and typer.confirm(
        f"Add build/ (where `ym build` keeps its records) to {gitignore}?", default=False
    ):
        add_to_gitignore(gitignore)
        console.print(f"Added build/ to {escape(str(gitignore))}.")
    return config


def open_in_editor(path: pathlib.Path) -> str:
    """
    Opens 'path' in $VISUAL or $EDITOR, detached, or else the system's opener.
    Returns what it was opened with.
    """
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if editor:
        command = [*shlex.split(editor), str(path)]
    elif sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
        return "the system opener"
    elif sys.platform == "darwin":
        command = ["open", str(path)]
    else:
        command = ["xdg-open", str(path)]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return command[0]


def edit_file(console: Console, ym_app: "Ymprint", path: pathlib.Path, live: bool, document: bool = True) -> int:
    """Opens 'path' in the editor and, for a document, runs live mode on it in the foreground."""
    is_document = document and path.suffix in DOCUMENT_SUFFIXES
    if live and is_document and not is_okular_installed():
        console.print(
            "[yellow]Live mode needs the Okular PDF viewer, which isn't installed, so only the editor "
            f"opens. Run `ym live {escape(path.name)}` once to install it, or pass --no-live.[/yellow]"
        )
        live = False
    try:
        opener = open_in_editor(path)
    except OSError as exc:
        console.print(f"[yellow]Could not open an editor ({escape(str(exc))}). Set $VISUAL or $EDITOR.[/yellow]")
    else:
        console.print(f"Opened {escape(path.name)} with {escape(opener)}.")
    if not live:
        return 0
    if not is_document:
        console.print(f"[dim]{escape(path.name)} is not a document, so live mode is not started.[/dim]")
        return 0
    return run_live(ym_app, path, console=console)


def browse(console: Console, eligible, start: pathlib.Path) -> Optional[pathlib.Path]:
    """
    A numbered folder browser over the eligible files. Folders holding some
    are shown bold, others greyed out (and can't be entered). Returns the
    chosen file, or None.
    """
    root = eligible.root
    folder = start.resolve()
    if folder != root and root not in folder.parents:
        folder = root
    while True:
        folders, files = eligible.listing(folder)
        where = folder.relative_to(root).as_posix() if folder != root else "."
        console.print(f"\n[bold]{escape(root.name)}[/bold] / {escape(where)}")
        entries: list[pathlib.Path] = []
        if folder != root:
            console.print("  [bold] 0[/bold]  ..")
        for sub, has_files in folders:
            if has_files:
                entries.append(sub)
                console.print(f"  [bold]{len(entries):>2}[/bold]  [bold cyan]{escape(sub.name)}/[/bold cyan]")
            else:
                console.print(f"  [dim]    {escape(sub.name)}/  (no documents)[/dim]")
        for f in files:
            entries.append(f)
            console.print(f"  [bold]{len(entries):>2}[/bold]  {escape(f.name)}")
        if not entries and folder == root:
            console.print("[yellow]There are no documents to edit in this project yet. Add one with `add`.[/yellow]")
            return None
        try:
            answer = typer.prompt("Open (q to quit)", default="q").strip().lower()
        except typer.Abort:
            return None
        if answer in {"q", "quit", ""}:
            return None
        if answer in {"0", ".."} and folder != root:
            folder = folder.parent
            continue
        if not answer.isdigit() or not 1 <= int(answer) <= len(entries):
            console.print("[yellow]Choose one of the numbers shown.[/yellow]")
            continue
        chosen = entries[int(answer) - 1]
        if chosen.is_dir():
            folder = chosen
            continue
        return chosen


def check_config(console: Console, config: pathlib.Path) -> None:
    """Stops with a clear message when the project config can't be read; warns about a second one beside it."""
    try:
        ProjectConfig(config)
    except ScaffoldError as exc:
        _fail(console, str(exc))
    others = other_configs(config)
    if others:
        console.print(
            f"[yellow]{escape(str(config.parent))} has {len(others) + 1} project configs; ymprint uses "
            f"{escape(config.name)} and ignores {escape(', '.join(o.name for o in others))}.[/yellow]"
        )


def require_project(console: Console, start: pathlib.Path) -> pathlib.Path:
    config = find_project_config(start)
    if config is None:
        _fail(console, f"No project config (*.ymprint.yml) at or above {start}. Start one with `init`.")
    check_config(console, config)
    return config


def build_project_cli(ym_app: "Ymprint", name: Optional[str] = None, *, render_commands: bool = False) -> Typer:
    """
    Returns a Typer app with `init`, `add`, `list`, `remove`, `rename`, `edit` and
    `schema` for 'ym_app': its add hooks, project template and starter document.
    With 'render_commands', it also has `ym`'s `convert`, `live`, `build`, `graph`
    and `schema`, and its own `schema` is `project-schema`.
    """
    cli_name = name or project_cli_name(ym_app)
    cli = Typer(name=cli_name, no_args_is_help=True, help="Start a ymprint project and keep its config up to date.")

    @cli.command(name="init")
    def init(
        folder: Annotated[Optional[str], typer.Argument(
            help="The folder for the project config. Default: choose the current folder or a parent."
        )] = None,
        name: Annotated[Optional[str], typer.Option(
            "--name", help="The project config's name: NAME.ymprint.yml. Default: the folder's name."
        )] = None,
        template: Annotated[Optional[str], typer.Option(
            "--template", metavar="FOLDER",
            help="Start from this project template: its config.yml starts the project config and its other files are copied in.",
        )] = None,
    ):
        """
        Start a project: write a project config (FOLDER.ymprint.yml) with an
        empty `_data` and `_build`, or start it from a project template.

        With no FOLDER, choose between the current folder and its parents, up
        to the git root or your home folder; the git root is the default.
        A project holds one project config: init refuses a folder inside a
        project, and one with a project inside it.
        """
        console = _console()
        if folder is None:
            here = pathlib.Path.cwd()
            existing = find_project_config(here)
            if existing is not None:
                _fail(console, str(ExistingProjectError(existing)))
            target = choose_folder(console, here, "Where should the project config go?")
        else:
            target = absolute(pathlib.Path(folder))
        create_project(console, target, name, template=absolute(pathlib.Path(template)) if template else ym_app.project_template)

    @cli.command(name="add")
    def add(
        path: Annotated[str, typer.Argument(help="The new file: a document (.yml) or a script (.py); with --data, a data file (new, or one you already have).")],
        data: Annotated[Optional[str], typer.Option(
            "--data", metavar="NAME", help="The file is data: declare it as the data source NAME (not built)."
        )] = None,
        from_: Annotated[Optional[str], typer.Option(
            "--from", metavar="NAME", help="The file produces the data source NAME (`from:`), so it is built."
        )] = None,
        partial: Annotated[Optional[str], typer.Option(
            "--partial", metavar="NAME",
            help="The file is a partial: declare it as NAME, for documents to `_include: NAME` (not built).",
        )] = None,
        notes: Annotated[bool, typer.Option(
            "--notes", help="Start the file with notes listing the project's data sources."
        )] = False,
        no_build: Annotated[bool, typer.Option(
            "--no-build", help="Create the file without adding it to `_build.documents` (e.g. a module that is only imported)."
        )] = False,
        no_schema: Annotated[bool, typer.Option(
            "--no-schema", help="Don't start a document with the line that points editors at the project's schema."
        )] = False,
        edit: Annotated[bool, typer.Option("--edit", help="Then open it, as `edit` does.")] = False,
        no_live: Annotated[bool, typer.Option("--no-live", help="With --edit: open the editor only.")] = False,
    ):
        """
        Create a document or script and register it in the project config.

        A plain file goes in `_build.documents` (unless a glob there already
        matches it); --data NAME declares it as a data source, --from NAME
        as a producer of one, and --partial NAME as a partial that documents
        include with `_include: NAME` (the project's `_add` rules don't apply). With no project yet, choose where to start one.
        The file is never overwritten: an existing file given --data (a
        spreadsheet, say) is registered as it is. A new document's first line
        points editors at the project's schema (`<app>.schema.json`, written or
        refreshed at the project root), so they check it as you type.
        """
        console = _console()
        if sum(bool(x) for x in (data, from_, partial)) > 1:
            _fail(console, "Use one of --data, --from and --partial.", code=2)
        if no_build and (data or from_ or partial):
            _fail(console, "--no-build is for plain documents and scripts; --data, --from and --partial files are never in `_build`.", code=2)
        target = absolute(pathlib.Path(path))
        config = find_project_config(target.parent)
        if config is not None:
            check_config(console, config)
        if config is None:
            console.print(f"[yellow]{escape(str(target.name))} is not in a project yet.[/yellow]")
            folder = choose_folder(console, target.parent, "Where should the project config go?")
            config = create_project(console, folder, None, template=ym_app.project_template)
        role = "data" if data else "from" if from_ else "partial" if partial else None

        def summary(result) -> None:
            if result.existing:
                console.print(f"[green]Registered the existing file {escape(str(result.written))}.[/green]")
            else:
                console.print(f"[green]Created {escape(str(result.written))}.[/green]")
            for line in result.registered:
                console.print(f"Registered in {escape(config.name)}: {escape(line)}")
            if result.already_built:
                console.print(f"Not added to `_build.documents`: already built by {escape(result.already_built)}.")
            if result.schema is not None:
                console.print(f"Editors check it against {escape(config.parent.name + '/' + result.schema.name)}.")
            if no_build:
                console.print(f"Not registered in {escape(config.name)} (--no-build).")
            for note in result.notes:
                console.print(f"[yellow]{escape(note)}[/yellow]")

        try:
            result = add_file(
                ym_app, config, target, data_name=data or from_ or partial, role=role, notes=notes,
                build=not no_build, schema=not no_schema, on_written=summary,
            )
        except (ScaffoldError, YmprintAuthoringError) as exc:
            _fail(console, str(exc))
        if result.written is None:
            for note in result.notes:
                console.print(f"[yellow]{escape(note)}[/yellow]")
            raise typer.Exit(code=1)
        written = result.written
        if edit:
            code = edit_file(console, ym_app, written, live=not no_live, document=result.event.kind == "document")
            if code:
                raise typer.Exit(code=code)

    @cli.command(name="list")
    def list_(
        project: Annotated[Optional[str], typer.Option(
            help="A folder inside the project. Default: the current folder."
        )] = None,
    ):
        """
        List the project's documents and scripts, with what `ym build` would do
        with each, and its data sources.
        """
        console = _console()
        config = require_project(console, pathlib.Path(project or ".").expanduser().absolute())
        try:
            listing = list_project(ym_app, config)
        except (ScaffoldError, YmprintAuthoringError) as exc:
            _fail(console, str(exc))
        console.print(f"[bold]Project[/bold] {escape(str(listing.root))}  ({escape(config.name)})")
        steps = Table(title="Documents and scripts", title_justify="left", show_edge=False)
        for column in ("File", "Kind", "Built by", "Status"):
            steps.add_column(column)
        colours = {"up-to-date": "dim", "would build": "yellow", "missing": "red", "unknown": "red"}
        for step in listing.steps:
            status = step.status + (f" ({'; '.join(step.reasons)})" if step.reasons else "")
            colour = colours.get(step.status, "")
            steps.add_row(
                escape(step.id), step.kind, escape(step.origin),
                f"[{colour}]{escape(status)}[/{colour}]" if colour else escape(status),
            )
        if listing.steps:
            console.print(steps)
        else:
            console.print("No documents or scripts yet. Add one with `add`.")
        sources = Table(title="Data sources", title_justify="left", show_edge=False)
        for column in ("Name", "Read from / produced by", "File"):
            sources.add_column(column)
        for source in listing.sources:
            arrow = "<- " if source.produced else ""
            exists = "[green]exists[/green]" if source.exists else (
                "[yellow]not produced yet[/yellow]" if source.produced else "[red]missing[/red]"
            )
            sources.add_row(escape(source.name), escape(arrow + source.origin), exists)
        if listing.sources:
            console.print(sources)
        else:
            console.print("No data sources yet.")
        if listing.problem:
            console.print(f"[red]`ym build` cannot plan this project: {escape(listing.problem)}[/red]")

    @cli.command(name="remove")
    def remove(
        path: Annotated[str, typer.Argument(help="The document, script or data file to take out of the project.")],
        delete: Annotated[bool, typer.Option("--delete", help="Also delete the file (after you confirm).")] = False,
    ):
        """
        Take a file out of the project config: `_build.documents`, `_data`,
        `from:` lists and `_render`. The file stays unless --delete.
        """
        console = _console()
        target = absolute(pathlib.Path(path))
        config = require_project(console, target.parent)
        try:
            result = remove_file(ym_app, config, target)
        except (ScaffoldError, YmprintAuthoringError) as exc:
            _fail(console, str(exc))
        for change in result.changes:
            console.print(f"{escape(config.name)}: {escape(change)}.")
        if result.still_built_by and not (delete and target.exists()):
            console.print(
                f"[yellow]{escape(result.relative)} is still built: `_build.documents` entry "
                f"`{escape(result.still_built_by)}` matches it. Change that glob to leave it out.[/yellow]"
            )
        if not result.changes and not result.still_built_by:
            console.print(f"{escape(result.relative)} is not registered in {escape(config.name)}.")
        for note in result.notes:
            console.print(f"[yellow]{escape(note)}[/yellow]")
        if result.readers:
            console.print("[yellow]These steps read data this file provided, on their last build:[/yellow]")
            for reader in result.readers:
                console.print(f"[yellow]  {escape(reader)}[/yellow]")
        if delete:
            if not target.exists():
                console.print(f"{escape(result.relative)} does not exist, so there is nothing to delete.")
            elif typer.confirm(f"Delete {result.relative}?", default=False):
                target.unlink()
                console.print(f"Deleted {escape(result.relative)}.")
            else:
                console.print("Kept the file.")
                if result.still_built_by:
                    console.print(
                        f"[yellow]It is still built: `_build.documents` entry `{escape(result.still_built_by)}` "
                        "matches it. Change that glob to leave it out.[/yellow]"
                    )

    @cli.command(name="rename")
    def rename(
        path: Annotated[str, typer.Argument(help="The document, script, data file or folder to rename or move.")],
        to: Annotated[str, typer.Argument(help="Its new name or path. Without an extension, it keeps its own.")],
    ):
        """
        Rename or move a file or folder in the project, and point the project
        config at its new name: `_build.documents`, `_data`, `from:` lists and
        `_render` (for a folder, every entry under it, globs too).
        """
        console = _console()
        source = absolute(pathlib.Path(path))
        config = require_project(console, source.parent)
        new = pathlib.Path(to)
        if not new.suffix and not source.is_dir():
            new = new.with_name(new.name + source.suffix)
        # A bare name stays in the file's folder; a path is from here, as for mv.
        target = absolute(source.parent / new if len(new.parts) == 1 else new)
        try:
            result = (rename_folder if source.is_dir() else rename_file)(ym_app, config, source, target)
        except (ScaffoldError, YmprintAuthoringError, OSError) as exc:
            _fail(console, str(exc))
        console.print(f"Renamed {escape(result.old)} to {escape(result.new)}.")
        for change in result.changes:
            console.print(f"{escape(config.name)}: {escape(change)}.")
        for note in result.notes:
            console.print(f"[yellow]{escape(note)}[/yellow]")

    @cli.command(name="block")
    def block(
        partial: Annotated[Optional[str], typer.Argument(help="The partial (.yml) to make a block.")] = None,
        code: Annotated[Optional[str], typer.Option("--code", "-c", help="The block's code, e.g. _beamcheck. Default: the file's name, without underscores.")] = None,
        remove: Annotated[Optional[str], typer.Option("--remove", help="Take this block out of the project (its partial stays).")] = None,
    ):
        """
        Make a partial a block of the project: `_beamcheck_b1: {span: 7.5}` in any
        document then renders the partial with those values. Its `_vars` are the
        block's fields. Without arguments, list the project's blocks.
        """
        from ..partial_blocks import config_blocks
        from ..partials import catalog_for
        from ..scaffold import add_block, remove_block

        console = _console()
        start = absolute(pathlib.Path(partial)).parent if partial else pathlib.Path.cwd()
        config = require_project(console, start)
        try:
            if remove:
                result = remove_block(ym_app, config, remove)
            elif partial:
                source = absolute(pathlib.Path(partial))
                chosen = code or "_" + re.sub(r"[^A-Za-z0-9]", "", source.stem)
                result = add_block(ym_app, config, source, chosen)
            else:
                blocks = config_blocks([config], catalog_for(config.parent))
                if not blocks:
                    console.print("No blocks yet. `ymproj block partials/beam_check.yml` makes one.")
                for found_code, found in blocks.items():
                    try:
                        params = [n for n in found.ym_schema.model_fields if n != "vars"]
                        console.print(f"{found_code}  from {found.data_name} ({escape(str(found.partial_path().relative_to(config.parent)))}): {', '.join(params) or 'no parameters'}")
                    except Exception as exc:  # noqa: BLE001
                        console.print(f"{found_code}  from {found.data_name}: [red]{escape(str(exc))}[/red]")
                return
        except (ScaffoldError, YmprintAuthoringError, OSError) as exc:
            _fail(console, str(exc))
        for change in result.changes:
            console.print(f"{escape(config.name)}: {escape(change)}.")
        if partial and not remove:
            params = ", ".join(f"{p}: …" for p in result.params)
            console.print(f"Use it in a document as `- {result.code}_b1: {{{params}}}`; its results are then b1.<name>.")
        for note in result.notes:
            console.print(f"[yellow]{escape(note)}[/yellow]")

    @cli.command(name="edit")
    def edit(
        folder: Annotated[Optional[str], typer.Argument(
            help="Where to start browsing. Default: the project root."
        )] = None,
        no_live: Annotated[bool, typer.Option("--no-live", help="Open the editor only; don't start live mode.")] = False,
    ):
        """
        Pick a document from the project and open it: in $VISUAL or $EDITOR
        (a GUI editor, opened alongside), with `ym live` running on it here.
        """
        console = _console()
        start = pathlib.Path(folder).expanduser().absolute() if folder else pathlib.Path.cwd()
        config = require_project(console, start)
        try:
            eligible = eligible_files(ym_app, config)
        except (ScaffoldError, YmprintAuthoringError) as exc:
            _fail(console, str(exc))
        chosen = browse(console, eligible, start if folder else config.parent)
        if chosen is None:
            return
        code = edit_file(console, ym_app, chosen, live=not no_live)
        if code:
            raise typer.Exit(code=code)

    # `ym schema` prints the schema, and editors (YmStudio among them) call it,
    # so with the render commands in this CLI too this one goes by another name.
    @cli.command(name="project-schema" if render_commands else "schema")
    def project_schema(
        yes: Annotated[bool, typer.Option("--yes", "-y", help="Don't ask before changing documents.")] = False,
        dry_run: Annotated[bool, typer.Option("--dry-run", help="Only say what would change.")] = False,
    ):
        """
        Give editors the project's schema: write or refresh its schema file at
        the project root, and start each document that has no schema line yet
        with one pointing at it. For documents written before `add` did this.
        """
        console = _console()
        config = require_project(console, pathlib.Path.cwd())
        try:
            plan = plan_schema(ym_app, config)
        except (ScaffoldError, YmprintAuthoringError) as exc:
            _fail(console, str(exc))
        root = config.parent
        state = "refresh" if plan.schema.exists() else "write"
        console.print(f"Schema file: {escape(str(plan.schema.relative_to(root)))} ({state}).")
        if plan.pointed:
            n = len(plan.pointed)
            console.print(f"{n} document{'s already name' if n != 1 else ' already names'} a schema, and {'stay' if n != 1 else 'stays'} as {'they are' if n != 1 else 'it is'}.")
        if plan.missing:
            console.print("These get a first line naming the schema:")
            for path in plan.missing:
                console.print(f"  {escape(path.relative_to(root).as_posix())}")
        else:
            console.print("Every document already names a schema.")
        if dry_run:
            return
        if plan.missing and not yes and not typer.confirm("Go ahead?", default=True):
            raise typer.Exit(code=1)
        try:
            written = apply_schema(ym_app, plan)
        except OSError as exc:
            _fail(console, str(exc))
        done = f"{'Wrote' if written else 'Kept'} {escape(plan.schema.name)}"
        console.print(f"[green]{done}; {len(plan.missing)} document{'s' if len(plan.missing) != 1 else ''} pointed at it.[/green]")
        if plan.missing:
            console.print(f"Building the project keeps {escape(plan.schema.name)} up to date from now on.")

    if render_commands:
        from .main import build_cli

        cli.info.help = "Start a ymprint project, add to it and build it."
        cli.registered_commands.extend(build_cli(ym_app).registered_commands)
    return cli


def _default_project_cli() -> Typer:
    from ..app import default_app
    return default_app.project_cli()


app = _default_project_cli()
