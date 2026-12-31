# CLI reference

YMPrint installs a single command, `ym`, with these subcommands.

```bash
ym --help
```

| Command | What it does |
| --- | --- |
| [`ym convert`](#ym-convert) | Render a YAML file to PDF (once per parameter set, if it has them). |
| [`ym live`](#ym-live) | Render, open the PDF in Okular, which will hot-reload on every save. |
| [`ym daemon`](#ym-daemon) | Render on request for an editor, speaking JSON lines; stays loaded between renders. |
| [`ym build`](#ym-build) | Build the project's documents and scripts in dependency order, skipping what's up to date. |
| [`ym graph`](#ym-graph) | Print the project's dependency graph. |
| [`ym schema`](#ym-schema) | Print a JSON Schema for documents, for editors. |
| [`ym partial`](#ym-partial) | Show what a partial takes and gives, or list the project's partials. |
| [`ym fonts`](#ym-fonts) | List the fonts documents can name, or find one. |

## `ym convert`

Render a YAML file to a PDF. A document with a `_render` entry in the project config is
rendered as it says: once per parameter set, to its `output`. See
[Parameterized documents](../guide/parameterized-documents.md).

```bash
ym convert SRC [--dest DEST] [--config-dir DIR] [--var NAME=VALUE ...] [--only NAME=VALUE ...] [--strict-fonts]
```

| Argument | Required | Meaning |
| --- | --- | --- |
| `SRC` | ✅ | Path to the source YAML report. |
| `--dest` | | Output PDF path. Defaults to the source path with a `.pdf` extension, written next to the source file. |
| `--config-dir` | | Directory holding a config file. It is layered over any project config found by searching the source file's parent directories, which in turn is layered over the internal defaults. |
| `--var` | | Set a variable, `NAME=VALUE` (repeatable), over the document's `_vars`. Renders once, ignoring the document's parameter sets. Values are read as YAML scalars. |
| `--only` | | Render only the parameter sets with `NAME=VALUE` (repeatable). |
| `--strict-fonts` | | Stop with an error when a font can't be found, rather than drawing it in DejaVuSans. See [When a font can't be found](fonts.md#when-a-font-cant-be-found). |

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
ym live SRC [--dest DEST] [--config-file FILE] [--var NAME=VALUE ...] [--only NAME=VALUE ...] [--no-viewer]
```

| Argument | Required | Meaning |
| --- | --- | --- |
| `SRC` | ✅ | YAML file to render and watch. |
| `--dest` | | Output PDF path. Defaults to the source path with a `.pdf` extension. |
| `--config-file` | | A config file layered over any discovered project config. |
| `--var` | | Set a variable, `NAME=VALUE` (repeatable). |
| `--only` | | For a document with parameter sets: preview the one set with `NAME=VALUE`, written to its `output`. Without it, live mode previews the `_vars` defaults. |
| `--no-viewer` | | Don't check for or open Okular: keep the terminal panel and the PDF up to date, and open the PDF in any viewer that reloads by itself. |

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

## `ym daemon`

Live mode for editors. The daemon loads the application once and renders whenever it's
asked, so only the first render pays for loading Python's libraries; after that a render
takes about as long as `ym live`'s. It's what an editor such as YmStudio runs in the
background for its preview.

```bash
ym daemon [SRC] [--dest DEST] [--config-file FILE] [--var NAME=VALUE ...] [--only NAME=VALUE ...] [--no-watch]
```

| Argument | Required | Meaning |
| --- | --- | --- |
| `SRC` | | A document to render straight away. Others can be requested later. |
| `--dest`, `--config-file`, `--var`, `--only` | | As for `ym live`, for `SRC`. |
| `--no-watch` | | Render only when asked. By default a document is also re-rendered when it, its config or the files it read change, as in `ym live`. |

The daemon reads one JSON object per line on stdin and writes one per line on stdout.
Everything else (prints from hooks, warnings) goes to stderr. It ends when stdin closes,
so it never outlives the editor that started it.

**Requests.** `id` is optional and is echoed in the reply.

```json
{"id": 1, "cmd": "render", "source": "note.yml"}
{"id": 2, "cmd": "render", "source": "beam.yml", "dest": "out/beam.pdf", "config": "calc.ymprint.yml", "vars": {"span": "6 m"}, "only": {"member": "B02"}}
{"id": 3, "cmd": "render", "source": "note.yml", "text": "Title:\n  - Not saved yet.\n"}
{"id": 4, "cmd": "forget", "source": "note.yml"}
{"id": 5, "cmd": "project", "path": "note.yml"}
{"id": 6, "cmd": "add", "path": "6-docs/check.yml", "notes": true}
{"id": 7, "cmd": "build", "path": ".", "targets": ["6-docs/check.yml"], "all": false}
{"id": 8, "cmd": "ping"}
{"id": 9, "cmd": "remove", "path": "6-docs/old.yml", "delete": false}
{"id": 10, "cmd": "rename", "path": "6-docs/check.yml", "to": "check-2.yml"}
{"id": 11, "cmd": "inspect", "source": "note.yml", "text": "..."}
{"id": 12, "cmd": "pdf", "path": "arch/A-set.pdf", "thumbs": 200}
{"id": 13, "cmd": "underlay", "path": "arch/A-set.pdf", "page": 2, "image_px": 6000}
{"id": 14, "cmd": "init", "path": "jobs/1753"}
{"id": 15, "cmd": "partial", "doc": "note.yml", "name": "beam_check"}
{"cmd": "quit"}
```

- `render` with `text` renders that text as if it were the file at `source`, an editor's
  unsaved changes: relative paths, config discovery and error messages are the file's. The
  file isn't read or written.
- `render` with `"report": true` also returns what `inspect` would, from the same run, in
  the `rendered` event's `report`, so an editor needn't run the document twice. Each of its
  `blocks` then has `outputs`: what a `_py` block printed (its own and any program it
  started, in order), its last value and what it passed to `ym.display()`, and an error that
  stopped it. An output is `{"type": "stream", "name": "stdout", "text": ...}`,
  `{"type": "display", "mime": ..., "data": ..., "type_name": ...}` (the richest of
  `text/html`, `image/svg+xml`, `image/png`, `image/jpeg`, `text/markdown` and
  `text/plain`; HTML that needs scripts is passed over, with a `note`) or
  `{"type": "error", "text": ...}`. The block's `ms` is how long it ran.
- `project` describes the project around a file or folder: its `root`, `config`, `steps`
  (each document and script, with `id`, `path`, `kind`, `origin`, and the `status` and
  `reasons` a dry-run build gives) and `sources` (each `_data` entry, with `name`, `origin`,
  `produced`, `exists`, and `partial`: whether its file is shaped like content, a partial,
  rather than data). Outside any project, `root` is `null`.
- `add` creates and registers a document or script, as `ymproj add PATH` does (with the
  project's `_add` rules, and the add hooks of the application and of the project's `_hooks`), and replies with its `path`.
  `"partial": NAME` (or `true`, a name from the file's) adds a partial, as `--partial NAME` does, and
  `"data": NAME` (or `true`) a data file, as `--data NAME` does; either is declared in `_data`.
- `remove` takes a file out of the project config, as `ymproj remove PATH` does, and
  replies with the `changes`, `still_built_by` (a glob that still builds it, or `null`),
  `readers` and `notes`. With `"delete": true` it deletes the file too (`"deleted": true`);
  an editor may rather move it to the trash itself.
- `rename` renames or moves a file or folder and updates the project config, as `ymproj rename` does.
- `block` makes the partial `path` a block of its project (`code`), as `ymproj block` does; with `remove` (a code), it takes the block out. The reply is `blocked`: `code`, `source`, `params`, `changes`, `notes`.
- `choices` gives the values each field of the block `code` (a code, or a whole key such as `_address_home`) may take, given the fields set in `value`, from the block's choices function. `doc`, optional, is the document it's in, for a function that reads the project's files. The reply is `choices`: `code`, `fields` (`{name: {"choices": [{"value", "label"}], "note"}}`; a field not named isn't narrowed) and `error` (text, or null). A block without choices replies with no fields.
  `to` is a path, relative to the file's folder unless absolute. The reply has `old` and
  `new` (relative to the project), `path` and `changes`.
- `inspect` renders the document once, to a temporary file, and reports its variables:
  `vars` (each with `name`, `type`, `repr`, `source`: `_vars`, `_data`, the block that made
  it, `import`...), `blocks` (the names `available` before each block and those it
  `defined`), `templates` (each `{{ }}` expression where it's used: its `output`, and
  `undefined` when a name in it isn't defined there) and `error` (why the render stopped, or
  `null`). It runs in the application, so a custom app's blocks, fonts and hooks apply.
  `text` is optional, as for `render`.
- `pdf` and `underlay` are for a drawing editor that draws over a PDF page (YmStudio's).
  `pdf` lists a PDF's pages: each one's `page` (from 1), `size` (points, as shown, so a
  rotated page's are turned), `label` and `rotation`, and with `thumbs` (pixels) a small
  PNG of it as a data URL in `thumb`. `underlay` gives a page to draw over: its `size`,
  an `image` (`url`, a PNG data URL; `box`, the part of the page it shows, in points;
  `dpi`), its `lines` (`[x0, y0, x1, y1]`) and `curves` (`[x, y, x, y, ...]`, flattened)
  for snapping, and `scales`, the scale notes in its text ("1/4" = 1'-0"", "1:50") with
  where each is. Points are the page's as shown, from its top-left corner. The lines are
  cleaned up for snapping: the same line drawn twice is one, lines along the same line
  that overlap are merged, lines under 2 pt (hatching) are dropped, and small filled
  shapes without an outline (text drawn as outlines) are left out. Optional: `image_px`,
  the image's longest side (6000 by default); `clip`, `[x0, y0, x1, y1]` in points, an
  image of that part only (a sharper one, when zoomed in); `"lines": false`, the image
  only.
- `init` starts a project in the folder `path` (made if need be), as the application's
  `init` does: a project config named after the folder, from the application's project
  template when it has one. It replies with the `config` and the template files `copied`.
  The home folder, and a folder already in a project, are refused with an `error`.
- `partial` reads a partial without running it, as `ym partial --doc` does: it finds `name`
  as the document `doc`'s `_include` would (a `_data` name of the document or its project,
  or an absolute path) and replies with `partials` (the document's data names that are
  partials) and what `ym partial --json` gives (`path`, `about`, `params`, `needs`,
  `creates`, `data`, `includes`, `headings`). Without `name`, only `partials`. A partial
  that isn't there or can't be read is reported in `error`, not as an `error` event: an
  `_include` being typed is often incomplete.
- `build` runs `ym build` on the project, sending a `step` event as each step finishes, then
  `built` with `ok`, `seconds`, `counts` and every step. The daemon renders nothing else
  until the build ends.

Each render and inspection runs in its document's folder, where its Python opens relative
files, so one daemon serves documents anywhere (`any_folder` in `features`). The documents'
Python, and any program it starts, read an empty stdin: the request pipe is the daemon's
alone, so nothing can wait on it or read a request meant for the daemon. Their stdout goes
to the daemon's stderr, since the daemon writes its messages to a stdout of its own, so a
program's output can't break a message. matplotlib runs headless (`MPLBACKEND=Agg`, unless
it is set).

Each document gets a session that lasts until it's forgotten, so a locked destination is
handled as in live mode: the daemon renders to a local preview copy (`"locked": true`, and
`pdf` names the copy) and saves it over the destination when the session ends.

**Events.**

```json
{"event": "ready", "protocol": 1, "app": "ym", "ymprint": "0.47.0", "watch": true, "features": ["text", "block_occurrence", "project", "add", "build", "remove", "rename", "inspect", "any_folder", "slides", "nested_frame", "page", "drawing", "add_partial", "render_report", "outputs", "underlay", "init", "partial", "add_data", "conditional", "project_path", "rename_folder", "partial_blocks", "block_choices"]}
{"event": "rendering", "id": 1, "source": "/work/note.yml", "trigger": null}
{"event": "rendered", "id": 1, "ok": true, "source": "/work/note.yml", "pdf": "/work/note.pdf", "destination": "/work/note.pdf", "trigger": null, "ms": 31, "locked": false, "inputs": ["/work/values.yml"], "warnings": []}
{"event": "rendered", "id": 1, "ok": false, "...": "...", "error": {"kind": "authoring", "type": "BlockError", "message": "...", "text": "...", "block": "_p"}}
{"event": "error", "id": 5, "message": "no such document: missing.yml"}
{"event": "project", "id": 5, "root": "/work", "config": "/work/work.ymprint.yml", "steps": [{"id": "6-docs/check.yml", "path": "/work/6-docs/check.yml", "kind": "document", "origin": "_build.documents", "status": "would build", "reasons": ["never built"]}], "sources": []}
{"event": "added", "id": 6, "path": "/work/6-docs/check.yml", "existing": false, "registered": ["_build.documents: 6-docs/check.yml"], "notes": []}
{"event": "step", "id": 7, "step": "6-docs/check.yml", "status": "built", "seconds": 0.4, "...": "..."}
{"event": "built", "id": 7, "ok": true, "seconds": 0.5, "counts": {"built": 1, "up-to-date": 0, "failed": 0}, "steps": ["..."]}
{"event": "pong", "id": 8}
{"event": "removed", "id": 9, "relative": "6-docs/old.yml", "changes": ["removed `6-docs/old.yml` from `_build.documents`"], "still_built_by": null, "readers": [], "notes": [], "deleted": false}
{"event": "renamed", "id": 10, "old": "6-docs/check.yml", "new": "6-docs/check-2.yml", "path": "/work/6-docs/check-2.yml", "changes": ["`_build.documents`: `6-docs/check.yml` is now `6-docs/check-2.yml`"], "notes": []}
{"event": "inspected", "id": 11, "vars": [{"name": "d", "type": "int", "repr": "4", "json": 4, "source": "_py"}], "blocks": [{"key": "_py", "available": ["ym"], "defined": ["d"]}], "templates": {"d": [{"output": "4", "where": "prose", "text": "The value of d is 4", "pos": 0}]}, "error": null}
{"event": "pdf", "id": 12, "path": "/work/arch/A-set.pdf", "pages": [{"page": 1, "size": [3024.0, 2160.0], "label": "", "rotation": 0, "thumb": "data:image/png;base64,..."}]}
{"event": "underlay", "id": 13, "path": "/work/arch/A-set.pdf", "page": 2, "size": [3024.0, 2160.0], "image": {"url": "data:image/png;base64,...", "box": [0, 0, 3024.0, 2160.0], "dpi": 142.9}, "lines": [[880.0, 1020.0, 1560.0, 1020.0]], "curves": [], "scales": [{"text": "1/2\" = 1'-0\"", "box": [893.7, 1690.64, 942.05, 1700.59]}], "counts": {"segments": 12566, "lines": 1982, "curves": 195, "glyphs_skipped": 21}}
{"event": "initialized", "id": 14, "config": "/work/jobs/1753/1753.ymprint.yml", "copied": ["project.yml"]}
{"event": "partial", "id": 15, "partials": ["beam_check"], "error": null, "reader": "ymprint", "path": "/work/lib/beam_check.yml", "about": "...", "params": [{"name": "span", "default": 6.0, "note": "m, the clear span"}], "needs": [], "creates": [], "data": [], "includes": [], "headings": []}
{"event": "forgotten", "id": 4}
{"event": "bye"}
```

A failed render is a `rendered` event with `"ok": false`. Its `error.kind` is `authoring`
(a mistake in the document), `hook` (a render hook failed) or `render`
(anything else). `error.text` is the same explanation `ym live` shows, as plain text. A
YAML syntax error also gives `file`, `line` and `column`. An error in a block gives `block`
(its key) and `occurrence`: the how-manyth block with that key it is in its document, 1 for
the first, so an editor can mark it. An error in a partial adds `include_chain`, the files
from the document to the partial.

Every `rendered` event (a failed one too, once the page setup was read) gives `page`: the
page size, the first page template's margins and the content box a block may fill on any
page, in points. YmStudio's drawing editor shows the page and keeps a drawing within the
content box:

```json
{"size": [595.28, 841.89], "margins": {"top": 72.0, "right": 72.0, "bottom": 72.0, "left": 72.0}, "content": {"width": 451.28, "height": 697.89}}
```

A rendered [slide deck](#slides) also gives `slides`: the layouts it can use and where each
slide landed, so an editor can show a deck's frames:

```json
{"layouts": {"two-column": {"frames": [{"name": "left", "box": [0, 0.25, 0.48, 0.75], "fraction": [0, 0.25, 0.48, 0.75], "valign": "top", "overflow": "shrink"}, "..."]}, "...": {}},
 "pages": [{"slide": 2, "page": 2, "title": "Two sides", "layout": "two-column", "template": "content", "size": [960, 540],
            "frames": [{"name": "left", "box": [60, 155, 403.2, 345], "scale": 1.0, "filled": true}, "..."]}]}
```

A layout frame's `box` is as written (fractions of the content box, or points above 1), and
`fraction` is the same box as fractions of the first template's content box. A slide's frame
`box` is `[left, top, width, height]` in points from the page's top-left corner; `scale` is
below 1 when its content was shrunk to fit, and `filled` is false for a frame with nothing in it.

A
re-render caused by watching has no `id`, and its `trigger` names the file that changed.
`features` in `ready` lists what this ymprint's daemon does beyond 0.21's (`text`,
`block_occurrence`, `project`, `add`, `build`, `remove`, `rename`; `inspect` and
`any_folder` since 0.25.2; `slides` since 0.27.0; `nested_frame`, a `_frame` anywhere in a slide's content, since 0.28.0; `page`, the page on each `rendered` event, since 0.29.0; `drawing`, the `_drawing` block, since 0.30.0; `add_partial`, `"partial"` in an `add` request, since 0.34.0; `render_report`, `"report"` on a `render`, and `outputs`, each block's outputs in a report, since 0.35.0; `underlay`, the `pdf` and `underlay` requests and drawings over a PDF page, since 0.36.0; `init` and `partial`, those requests, since 0.39.0; `add_data`, `"data"` in an `add` request, since 0.41.0; `conditional`, the `_conditional` key, its errors and the blocks of the branch not taken counted as blocks, since 0.43.1; `project_path`, the document's project root importable during renders and inspections, its modules imported afresh each time, since 0.44.0; `rename_folder`, a folder in a `rename` request, since 0.45.0; `partial_blocks`, `_blocks` in the project config and `"blocks"` in a `project` reply, since 0.46.0; `block_choices`, the `choices` request and choices checked at render, since 0.47.0), so an editor can tell. Messages are ASCII-only JSON, so they read the same through any pipe encoding.

## `ym build`

Build the project: every document and script, in dependency order, if stale. See
[Building a project](../guide/building-projects.md). If the project has an editor schema (`ym.schema.json` at
its root), `build` refreshes it to match the installed blocks; see
[Editor support](../guide/editor-support.md).

```bash
ym build [TARGET ...] [--all] [--dry-run] [--project DIR] [--strict-fonts]
```

| Argument | Meaning |
| --- | --- |
| `TARGET` | Documents or scripts to build, with whatever they need. Default: the whole project. |
| `--all` | Rebuild every step, stale or not. |
| `--dry-run` | Print what would be built and why, without building. |
| `--project` | A directory inside the project. Default: the current directory. |
| `--strict-fonts` | Fail a document when a font can't be found, rather than drawing it in DejaVuSans. |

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
ym schema [--output FILE] [--sources] [--project DIR]
```

| Option | Meaning |
| --- | --- |
| `--output`, `-o` | Write the schema to FILE instead of printing it. |
| `--sources` | List each block and where its schema came from: `declared`, `partial` (a [block made from a partial](../guide/partials.md#blocks-made-from-partials)), `help_texts`, `docstring` or `load_failed`. |
| `--project` | A directory inside a project: add its [blocks made from partials](../guide/partials.md#blocks-made-from-partials) (`_blocks`), with each one's partial as `x-ym-partial`; its partials, so `_include` suggests their names and `with:` parameters, and its own fonts, so font fields suggest them. The project's schema file (written by `add` and `ym build`) has them already. |

## `ym partial`

Read a partial without running it, and print its parameters (with their defaults and
notes), the names it needs, and the names it creates. With no name, list the project's
partials. See [Seeing what a partial takes](../guide/partials.md#seeing-what-a-partial-takes).

```bash
ym partial [NAME] [--doc DOC] [--json]
```

| Argument | Meaning |
| --- | --- |
| `NAME` | A partial's `_data` name, or its file. Leave out to list the partials. |
| `--doc` | Find names as this document's `_include` would: its own `_data`, then its project's. Default: the project of the current directory. |
| `--json` | Print JSON: `path`, `about`, `params` (`name`, `default`, `note`), `needs` and `creates` (`name`, `where`), `data`, `includes` and `headings`. Listing, an object by name. |

## `ym fonts`

List the font families a document can name in `_style`, `_tablestyle` or
`<font name="…">`, in the order ymprint looks for them: the project's fonts, the fonts
bundled with ymprint, the standard PDF fonts, then the fonts installed on the computer. See
the [Fonts reference](fonts.md).

```bash
ym fonts [QUERY] [--all] [--json]
```

| Argument | Meaning |
| --- | --- |
| `QUERY` | Part of a family's name; case, spaces, hyphens and underscores are ignored. With no match, similar names are suggested and the exit code is 1. Leave out to list every family. |
| `--all` | Also list fonts ymprint can't use, with the reason (a licence that forbids embedding, or variable PostScript outlines). |
| `--json` | Print JSON: `fonts`, a list of `family`, `faces`, `source` (`project`, `bundled`, `PDF standard` or `system`), `format`, `truetype`, `usable`, `problem`, `notes` and `files`; and `suggestions`. |

The **Format** column says whether a family is TrueType (`.ttf`, `.ttc`) or OpenType with
PostScript outlines, which ymprint converts to TrueType when it is used; **Use** says
whether ymprint can embed it.

## `ymproj`

Start a project and keep its project config up to date. See
[Starting a project](../guide/starting-a-project.md).

```bash
ymproj init [FOLDER] [--name NAME] [--template FOLDER]
ymproj add PATH [--data NAME | --from NAME | --partial NAME | --no-build] [--notes] [--no-schema] [--edit] [--no-live]
ymproj list [--project DIR]
ymproj remove PATH [--delete]
ymproj rename PATH NEW
ymproj block [PARTIAL] [--code CODE] [--remove CODE]
ymproj schema [--dry-run] [--yes]
ymproj edit [FOLDER] [--no-live]
```

| Command | What it does |
| --- | --- |
| `init` | Writes `<folder>.ymprint.yml`. With no `FOLDER`, you choose the current folder or a parent, up to the git root or home; the git root is the default. `--name` names the file; `--template` starts it from a [project template](../guide/starting-a-project.md#project-templates). In a git repository, it asks whether to add `build/` to `.gitignore`. A project holds one project config: it refuses a folder inside a project, and a folder with a project inside it. |
| `add` | Creates `PATH` (a `.yml` document or `.py` script) and registers it: in `_build.documents`, or as data source `NAME` (`--data`), or as a producer of `NAME` (`--from`), or as the [partial](../guide/partials.md) `NAME` (`--partial`: a `.yml` file, declared by its path, that documents `_include: NAME`). `--no-build` creates it without registering it. Never overwrites: with `--data`, an existing file is registered as it is. `--notes` starts the file with the project's data sources; `--edit` then opens it as `edit` does. A plain document (not a partial) follows the project's [`_add` rules](../guide/starting-a-project.md#add-rules-add), if it has any. The add hooks in the project's [`_hooks`](../guide/starting-a-project.md#project-hooks-hooks) run too. A new document's first line points editors at the project's `ym.schema.json` (written or refreshed at the root); `--no-schema` leaves it out. See [Editor support](../guide/editor-support.md). |
| `list` | The documents and scripts, what puts each in the build, and their status from a dry-run build; then the data sources. |
| `remove` | Takes `PATH` out of `_build.documents`, `_data`, `from:` lists and `_render`, and warns about steps that read its data. `--delete` deletes the file after you confirm. |
| `rename` | Renames or moves the file or folder `PATH` to `NEW` and updates its entries (for a folder, every entry under it) in `_build.documents`, `_data`, `from:` lists and `_render`. A bare `NEW` stays in the file's folder; without an extension, it keeps its own. See [`ymproj rename`](../guide/starting-a-project.md#ymproj-rename). |
| `block` | Makes the partial `PARTIAL` a block of the project: a `_blocks` entry (`--code`, default the file's name without underscores or hyphens, `_beamcheck` for `beam-check.yml`) naming its `_data` name, which is added if the project doesn't declare one. Refuses a code that is already a block. `--remove CODE` takes a block out (its partial and `_data` entry stay). With no arguments, lists the project's blocks and their parameters. Refreshes the schema file, if there is one. See [Blocks made from partials](../guide/partials.md#blocks-made-from-partials). |
| `schema` | Writes or refreshes the project's schema file (`<app>.schema.json` at the project root) and starts each document without a `yaml-language-server` line with one, after listing them and asking. `--dry-run` only lists them; `--yes` doesn't ask. In an application's combined command (`project_cli()` with the render commands), it is `project-schema`, since `schema` prints the schema. See [Editor support](../guide/editor-support.md#documents-written-before-add-did-this). |
| `edit` | A numbered browser of the project's documents. The chosen one opens in `$VISUAL`/`$EDITOR` (or the system opener) with `ym live` running on it; `--no-live` opens the editor only. |

## Config discovery

YMPrint walks **up** from the source file's directory looking for a config file (a
`*.ymprint.yml` project config). The nearest match is used. A `--config-dir` (or
`--config-file`) is layered on top of it.

This enables a whole tree of documents to share one project style. See
[Configuration](../guide/configuration.md).

## Your own CLI

The `convert`, `live` and `daemon` commands can be served by your own application, with its own
blocks, render hooks and house style. For example, `calcsheet convert beam.yml`. The
`ymproj` commands can be too, with the application's own project template and document templates
(`app.project_cli()`), together with `convert`, `live`, `daemon`, `build`, `graph` and `schema`: `des add`,
`des build`. See [Custom applications](../guide/custom-applications.md) and
[Custom project apps](../guide/custom-project-apps.md).
