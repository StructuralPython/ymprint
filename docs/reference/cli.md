# CLI reference

YMPrint installs a single command, `ym`, with four subcommands.

```bash
ym --help
```

| Command | What it does |
| --- | --- |
| [`ym convert`](#ym-convert) | Render a YAML file to PDF (once per parameter set, if it has them). |
| [`ym live`](#ym-live) | Render, open the PDF in Okular, which will hot-reload on every save. |
| [`ym build`](#ym-build) | Build the project's documents and scripts in dependency order, skipping what's up to date. |
| [`ym graph`](#ym-graph) | Print the project's dependency graph. |

## `ym convert`

Render a YAML file to a PDF. A document with a `_render` entry in the project config is
rendered as it says: once per parameter set, to its `output`. See
[Parameterized documents](../guide/parameterized-documents.md).

```bash
ym convert SRC [--dest DEST] [--config-dir DIR] [--var NAME=VALUE ...] [--only NAME=VALUE ...]
```

| Argument | Required | Meaning |
| --- | --- | --- |
| `SRC` | ✅ | Path to the source YAML report. |
| `--dest` | | Output PDF path. Defaults to the source path with a `.pdf` extension, written next to the source file. |
| `--config-dir` | | Directory holding a config file. It is layered over any project config found by searching the source file's parent directories, which in turn is layered over the internal defaults. |
| `--var` | | Set a variable, `NAME=VALUE` (repeatable), over the document's `_vars`. Renders once, ignoring the document's parameter sets. Values are read as YAML scalars. |
| `--only` | | Render only the parameter sets with `NAME=VALUE` (repeatable). |

If any parameter set fails, the others still render, the failures are listed, and the
exit code is 1. `--dest` cannot be used with a document that has parameter sets.

A document that still has a [`_help`](blocks.md#block-help) block is rendered with its
help, and `ym convert` warns that it is there.

**Examples**

```bash
# Write report.pdf next to report.yml
ym convert report.yml

# Choose an explicit output path
ym convert report.yml --dest output/inspection.pdf

# Use a shared project config directory
ym convert report.yml --config-dir ../shared-config
```

On success it prints the resolved output path:

```text
✍️ .... 📝 ... PDF created: /path/to/report.pdf
```

## `ym live`

Render the PDF, open it in the [Okular](https://okular.kde.org/) viewer, and rebuild
automatically whenever the source (or the non-default config file) changes.

Ideal for live authoring.

```bash
ym live SRC [--dest DEST] [--config-file FILE] [--var NAME=VALUE ...] [--only NAME=VALUE ...]
```

| Argument | Required | Meaning |
| --- | --- | --- |
| `SRC` | ✅ | YAML file to render and watch. |
| `--dest` | | Output PDF path. Defaults to the source path with a `.pdf` extension. |
| `--config-file` | | A config file layered over any discovered project config. |
| `--var` | | Set a variable, `NAME=VALUE` (repeatable). |
| `--only` | | For a document with parameter sets: preview the one set with `NAME=VALUE`, written to its `output`. Without it, live mode previews the `_vars` defaults. |

**What it watches.** Live mode watches the source file and every config file in play
(the discovered project config, the `--config-file`, and a custom application's own
config), plus the files the document read: its [data files](../guide/data-sources.md),
`_img` images, `_loadjson` files and [PDF backgrounds](../guide/pdf-backgrounds.md). When any
of them changes, the PDF is re-rendered and Okular refreshes. The panel lists the files the
last render read under *inputs*.

A save is reloaded once the file has stopped changing, so a PDF that a design tool writes in
several steps isn't read half-written. If a render fails, the files it got as far as reading
stay watched: fixing a mistyped background path, or creating the missing PDF, re-renders.

**Starting from scratch.** If `SRC` does not exist yet, live mode offers to create a
minimal starter document at that path (after a confirming prompt) so you can begin
authoring immediately. Decline the prompt to exit without creating anything.

**Locked PDFs.** Some viewers (such as Okular on Windows) keep the PDF open and stop it
being replaced; live mode then overwrites the PDF in place instead. A sync client (such
as the Egnyte Drive client) can hold the PDF open for a moment after it is written. Live
mode retries briefly; if the PDF is still locked, it switches to rendering a local
preview copy, opens it in a new Okular window, and saves it over `--dest` when you press
`Ctrl+C` (or if live mode crashes). If the PDF is still locked at that point, live mode prints where the preview
is so you can copy it by hand.

```bash
ym live report.yml
```

**Help while you write.** Put [`_help`](blocks.md#block-help) in the document (`_help:
_table`, `_help: $beam`) and the next render shows the help, or the value, in a panel over
that page. Remove it when you're done: `ym build` refuses documents that still have one.

```text
YMPrint live mode  watching report.yml — Ctrl+C to quit
```

Edit and save your report in another window; the preview updates. Press `Ctrl+C` to stop.

:::{note}
Live mode uses **Okular** as the viewer. Install it via your system package manager (for
example `sudo apt install okular` on Debian/Ubuntu). See
[Installation → Live preview](../installation.md#live-preview-optional).
:::

## `ym build`

Build the project: every document and script, in dependency order, if stale. See
[Building a project](../guide/building-projects.md). If the project has an editor schema (`ym.schema.json` at
its root), `build` refreshes it to match the installed blocks; see
[Editor support](../guide/editor-support.md).

```bash
ym build [TARGET ...] [--all] [--dry-run] [--project DIR]
```

| Argument | Meaning |
| --- | --- |
| `TARGET` | Documents or scripts to build, with whatever they need. Default: the whole project. |
| `--all` | Rebuild every step, stale or not. |
| `--dry-run` | Print what would be built and why, without building. |
| `--project` | A directory inside the project. Default: the current directory. |

The exit code is 1 if any step failed. A document with a [`_help`](blocks.md#block-help)
block fails: `_help` is for writing, not for builds.

## `ym graph`

Print the project's data sources, their producers, and what each step read on its last build.

```bash
ym graph [--format text|dot|mermaid] [--project DIR]
```

## `ym schema`

Print a JSON Schema for documents: the blocks of the application and of installed
plugins, their fields, and the front matter. See
[Editor support](../guide/editor-support.md).

```bash
ym schema [--output FILE] [--sources]
```

| Option | Meaning |
| --- | --- |
| `--output`, `-o` | Write the schema to FILE instead of printing it. |
| `--sources` | List each block and where its schema came from: `declared`, `help_texts`, `docstring` or `load_failed`. |

## `ymproj`

Start a project and keep its project config up to date. See
[Starting a project](../guide/starting-a-project.md).

```bash
ymproj init [FOLDER] [--name NAME] [--force] [--template FOLDER]
ymproj add PATH [--data NAME | --from NAME | --no-build] [--notes] [--no-schema] [--edit] [--no-live]
ymproj list [--project DIR]
ymproj remove PATH [--delete]
ymproj edit [FOLDER] [--no-live]
```

| Command | What it does |
| --- | --- |
| `init` | Writes `<folder>.ymprint.yml`. With no `FOLDER`, you choose the current folder or a parent, up to the git root or home; the git root is the default. `--name` names the file; `--force` nests a project inside another; `--template` starts it from a [project template](../guide/starting-a-project.md#project-templates). In a git repository, it asks whether to add `build/` to `.gitignore`. |
| `add` | Creates `PATH` (a `.yml` document or `.py` script) and registers it: in `_build.documents`, or as data source `NAME` (`--data`), or as a producer of `NAME` (`--from`). `--no-build` creates it without registering it. Never overwrites: with `--data`, an existing file is registered as it is. `--notes` starts the file with the project's data sources; `--edit` then opens it as `edit` does. A plain document follows the project's [`_add` rules](../guide/starting-a-project.md#add-rules-add), if it has any. A new document's first line points editors at the project's `ym.schema.json` (written or refreshed at the root); `--no-schema` leaves it out. See [Editor support](../guide/editor-support.md). |
| `list` | The documents and scripts, what puts each in the build, and their status from a dry-run build; then the data sources. |
| `remove` | Takes `PATH` out of `_build.documents`, `_data`, `from:` lists and `_render`, and warns about steps that read its data. `--delete` deletes the file after you confirm. |
| `edit` | A numbered browser of the project's documents. The chosen one opens in `$VISUAL`/`$EDITOR` (or the system opener) with `ym live` running on it; `--no-live` opens the editor only. |

## Config discovery

YMPrint walks **up** from the source file's directory looking for a config file (a
`*.ymprint.yml` project config). The nearest match is used. A `--config-dir` (or
`--config-file`) is layered on top of it.

This enables a whole tree of documents to share one project style. See
[Configuration](../guide/configuration.md).

## Your own CLI

The `convert` and `live` commands can be served by your own application, with its own
blocks, render hooks and house style. For example, `calcsheet convert beam.yml`. The
`ymproj` commands can be too, with the application's own project template and document templates
(`app.project_cli()`), together with `convert`, `live`, `build`, `graph` and `schema`: `des add`,
`des build`. See [Custom applications](../guide/custom-applications.md) and
[Custom project apps](../guide/custom-project-apps.md).
