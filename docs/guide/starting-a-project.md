# Starting a project — `ymproj`

A project is a folder of documents, scripts and data with one project config,
`<name>.ymprint.yml`, at its root. The config names the project's
[data sources](data-sources.md) and lists the documents [`ym build`](building-projects.md)
builds. `ymproj` writes that config for you and keeps it up to date as you add files.
It ships with ymprint.

```bash
ymproj init                                     # start a project
ymproj add 4-design/design.yml --data design    # a data file, read as `design`
ymproj add 3-analysis/frame.py --from frame     # a script that produces `frame`
ymproj add 6-documentation/report.yml --notes   # a document `ym build` renders
ymproj add lib/beam_check.yml --partial beam_check  # a partial, for `_include: beam_check`
ymproj list                                     # what's in the project, and what's stale
ymproj edit                                     # pick a document; open it with `ym live`
ymproj rename 6-documentation/report.yml summary  # rename it; the config follows
ymproj remove 6-documentation/old.yml --delete  # take it out of the project
```

## `ymproj init`

`init` writes the project config. With no folder given, it offers the current folder and
each folder above it, up to the git root or your home folder, whichever comes first.
The git root is the default, so pressing Enter puts the project at the top of the repository:

```text
$ ymproj init
Where should the project config go?
  1  /home/me/bridge/calcs  (here)
  2  /home/me/bridge  (git root)
Folder [2]:
Created the project config /home/me/bridge/bridge.ymprint.yml.
Add build/ (where `ym build` keeps its records) to /home/me/bridge/.gitignore? [y/N]:
```

The config is named after its folder; `--name` chooses another name. It starts empty:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
# bridge.ymprint.yml
_data:
_build:
  documents: []
```

`ym build` keeps its records in `build/`. In a git repository, `init` asks whether to add
`build/` to `.gitignore`. It doesn't ask if a `.gitignore` already ignores it.

A project holds one project config, the way a git repository holds one `.git`. If the
folder is already inside a project, `init` says where that project's config is and stops.
It also stops if a folder under it already holds a project config, since the new project
would contain that one. Start the project somewhere else, or move the other project out
first. The project config can have any name ending in `.ymprint.yml`.

Folders a project never holds documents in don't count: hidden folders, virtual
environments, `node_modules`, `__pycache__` and `build/`.

The list never goes above the git root or your home folder, and never offers `/` or a
folder directly in it. When there is only one folder to offer, `init` still asks before
writing. A project in your home folder would contain everything under it, so `init` warns
and asks again (default no).

## `ymproj add`

`add PATH` creates a new file and registers it in the project config. The extension decides
what it is: `.yml` (or `.yaml`) is a document, `.py` is a script. Write extensions in lower
case, as `ym build` reads them. `add` never overwrites a file that exists: with `--data`, a
file that exists already (a spreadsheet from a colleague, say) is registered as it is.

| Command | The new file | In the project config |
| --- | --- | --- |
| `add report.yml` | A starter document. | Appended to `_build.documents`. |
| `add calc.py` | A script importing `data` and `publish`. | Appended to `_build.documents`. |
| `add design.yml --data design` | A data file: any extension ymprint has a loader for (`.yml`, `.yaml`, `.json`, `.csv`, `.xlsx`). An existing file is left as it is. `add` can't start an empty workbook: make it in Excel first. | `_data: {design: design.yml}`. Not built. |
| `add frame.py --from frame` | A script ending in `publish("frame", ...)`. | `_data: {frame: {from: frame.py}}`. |
| `add caps.yml --from caps` | A document with an `_export: {}` to fill in. | `_data: {caps: {from: caps.yml}}`. |
| `add lib/check.yml --partial check` | A [partial](partials.md): an opening comment, `_vars: {}` for its parameters, and a heading with content. | `_data: {check: lib/check.yml}`. Not built; documents `_include: check`. |

After these five commands, the project config reads:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
_data:
  design: design.yml
  frame:
    from: frame.py
  caps:
    from: caps.yml
_build:
  documents:
    - report.yml
    - calc.py
```

A few rules:

- **Globs.** If a `_build.documents` glob already matches the new document, such as
  `6-documentation/*.yml`, the document isn't added again. `add` says which entry builds it.
- **Producers.** A `--from` file isn't also added to `_build.documents`: naming it in `from:`
  is enough for `ym build` to run it. Several files can produce the same name; each new one
  joins the `from:` list.
- **Clashes.** `--data NAME` stops if `NAME` is already declared. `--from NAME` stops if
  `NAME` is read from a file rather than produced. Either way nothing is written.
- **Scripts.** `ym build` runs every script in `_build.documents` as a step, and `add`
  says so. For a module that is only imported, use `--no-build`: the file is created but
  not registered.
- **Editor schema.** A new `.yml` document starts with a line that points editors at
  `ym.schema.json` at the project root, which `add` writes or refreshes. Use `--no-schema`
  to leave it out. See [Editor support](editor-support.md).
- **Paths** are written relative to the project config, with `.` and `..` folded away:
  `add sub/../calc.yml` registers `calc.yml`.
- **No project yet.** If no project config is found above `PATH`, `add` offers to start
  one, in `PATH`'s folder or one of its parents, and asks before writing it.

The new document is the same starter `ym live` creates, titled from its file name. For
`6-documentation/report.yml`:

```yaml
Report:
  - >
    Start writing your report here. This paragraph sits under the heading above.
    Edit this file and save — live mode will hot-reload the PDF.
```

```{image} /_static/snippets/guide-starting-a-project-3.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 624px
```

`--notes` starts the file with a comment listing the project's data sources and how to
use them:

<!-- snippet: skip only comments and the starter shown above -->
```yaml
# Data sources in this project (from bridge.ymprint.yml):
#   design =  4-design/design.yml
#   frame  <- 3-analysis/frame.py
# Use them as {{ design }} in text, $design in blocks, and design in _py / _hc.
```

In a script, the hint is `design = data("design")`. A data source produced by a document
also lists that document's `_export` names: `#   DN01 <- DN01-deck-slab.yml: title, w_D, w_L`.

`--edit` opens the new file straight away, as `edit` does.

### How the config is edited

`ymproj` edits the project config in place and keeps what you wrote: comments, key order,
quotes and indentation. A comment that sits above the next key stays there when entries are
added or removed before it. It writes the file atomically, so a failure never leaves it
half-written. Paths are written relative to the config, with `/` separators. If a part it
changes is in flow style (`_data: {design: d.yml}`) or uses YAML anchors, the result is
still correct, but that part's layout may change; `ymproj` says so.

## `ymproj list`

`list` shows the project's documents and scripts, what puts each in the build, and what
`ym build` would do with it. It works this out with a dry run, so nothing is built. It also
lists the data sources and whether their files exist yet:

```text
Project /home/me/bridge  (bridge.ymprint.yml)
Documents and scripts
 File                         Kind      Built by      Status
 3-analysis/frame.py          script    from: frame   up-to-date
 6-documentation/report.yml   document  _build        would build (source changed)
Data sources
 Name     Read from / produced by    File
 design   4-design/design.yml        exists
 frame    <- 3-analysis/frame.py     exists
```

## `ymproj edit`

`edit` lists the project's documents in a numbered folder browser. Folders that contain
documents are highlighted. Folders without any are greyed out and can't be entered.
Choosing a file opens it in your editor and runs `ym live` on it, so the PDF updates each
time you save:

```text
bridge / .
   1  3-analysis/
      4-design/  (no documents)
   2  6-documentation/
Open (q to quit) [q]: 2

bridge / 6-documentation
   0  ..
   1  report.yml
Open (q to quit) [q]: 1
Opened report.yml with code.
```

The documents it offers are:

- everything `ym build` would run;
- any other `.yml` under the project that holds a mapping, such as a draft not yet added
  to the build.

It leaves out project configs, the files declared as `_data`, the `build/` folder, hidden
folders, and any folder holding a project config of its own (from before ymprint 0.25, which
stopped one project being started inside another).

The editor is `$VISUAL`, else `$EDITOR`, else your system's default opener for the file.
It is opened alongside, so it should be a GUI editor (VS Code, gedit, Sublime Text, …);
live mode runs in the terminal until Ctrl+C. `--no-live` opens the editor only. A script
opens in the editor only, and so does a document when the Okular viewer isn't installed
(run `ym live` once to install it).

## `ymproj remove`

`remove PATH` takes a file out of the project config:

- an exact entry in `_build.documents`;
- the `_data` entry that reads it;
- its place in a `from:` list. If it was the only producer, the whole entry goes;
- its `_render` entry.

If a `_build.documents` glob matches the file, `remove` leaves the glob alone and says the
file is still built. Change the glob to leave it out. (With `--delete`, there's nothing left
to build, so it doesn't say this.)

`remove` warns you when other steps read data the file provided, going by what they read
on their last build. Removing their source would break them.

The file itself stays. `--delete` deletes it too, after you confirm.

## `ymproj rename`

`rename PATH NEW` renames or moves a file and points the project config at its new name:

- exact entries in `_build.documents`;
- the `_data` entry that reads it, and its place in `from:` lists;
- its `_render` entry, which keeps its place.

`NEW` without a folder is a new name in the same folder; without an extension, the file
keeps its own (`ymproj rename calcs/beam.yml girder` gives `calcs/girder.yml`). The new
file must not exist.

If a `_build.documents` glob built the file and doesn't match its new name, `rename` adds
the new name to `_build.documents`, so the file is still built. Entries keep their style:
`./inputs/loads.csv` becomes `./inputs/wind.csv`. Other documents that name the file
themselves (in their own `_data`, say) are not changed.

`PATH` can be a folder. Then every entry under it follows: paths and globs in
`_build.documents` (`notes/*.yml` becomes `calcs/*.yml`), `_data` paths and `from:` lists,
`_render` keys and `_add.documents.template`. A file that a glob outside the folder built,
and that the glob no longer matches, gets an entry of its own. If the folder holds Python
files, `rename` reminds you that imports from it need the new name:

```text
$ ymproj rename notes calcs
Renamed notes to calcs.
p.ymprint.yml: `_build.documents`: `notes/*.yml` is now `calcs/*.yml`.
```

## Add rules — `_add`

A project can say how its new documents are added, so that every `add` continues it the
same way, whoever runs it and with whichever tool. The rules go in the project config:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
_add:
  documents:
    name: "DN{n:02d}-{name}"   # the file name: {n} the next number, {name} the name given
    data: "DN{n:02d}"          # each new document produces this data source
    template: _des/note.yml    # its starting text
    notes: true                # start it with the data-source notes
```

With these, `ymproj add deck-slab.yml` writes `DN01-deck-slab.yml`, registers it as
`DN01: {from: DN01-deck-slab.yml}` and starts it from `_des/note.yml`. The next document
is `DN02`. Every setting is optional.

- **`name`** is a pattern for the file name, without the extension. `{n}` is one more
  than the highest number already used, in the project's file names and data source names;
  `{n:02d}` pads it to two digits. `{name}` is the name given. A file named the project's
  way already (`add DN07-pier.yml`) keeps its name and number.
- **`data`** is a pattern for the data source the new document produces. Without it, the
  document goes in `_build.documents` as usual.
- **`template`** is a file, relative to the project config, that new documents start from.
  In it, `{{ new.title }}`, `{{ new.name }}`, `{{ new.n }}`, `{{ new.data_name }}`,
  `{{ new.file }}`, `{{ new.date }}` and `{{ new.author }}` are filled in. Any other
  `{{ }}` is left for the document's own Jinja. `new.author` is `$YMPRINT_AUTHOR`, or else
  git's `user.name`. `edit` doesn't offer the template as a document.
- **`notes`** starts each new document with the data-source notes, as `--notes` does.

The rules apply to plain documents. Files added with `--data`, `--from` or `--partial`,
and scripts, are added as before: a partial isn't numbered, and doesn't start from the
template. Changing the rules never rebuilds anything.

## Project hooks — `_hooks`

A project config can name hooks: functions of installed packages that run when its
documents are rendered or added. A folder of documents then has its own behaviour with
plain `ym` and `ymproj`, without an application of its own:

```yaml
# site_review.ymprint.yml
_hooks:
  before_add: site_report.name_file
  before_render: [site_report.carry_over, site_report.weather]
```

| Stage | Called with | Runs |
| --- | --- | --- |
| `before_render` | `event` | Before the document is read |
| `on_context` | `event, context` | Before its content is rendered |
| `after_render` | `event` | After the PDF is written |
| `before_add` | `event` | Before `add` creates a file; it may change `event.path` and `event.vars` |
| `add_template` | `event` | To give the new file's text (or `None`); comes before the `_add` template |
| `after_add` | `event` | After the file is written and registered |

They are the stages of an application's [render hooks](custom-applications.md#render-hooks)
and [add hooks](custom-applications.md#add-hooks), with the same events. Each name comes
from a package's [`ymprint.hooks` entry points](../reference/api.md#installed-hooks).

- **Only what the config names runs.** Installing a package doesn't turn its hooks on.
- **The nearest config decides**, as for the rest of the project config: a folder with a
  `*.ymprint.yml` of its own uses the hooks in that one, not those of a config above it.
- **Order.** An application's own hooks run first, then the config's in the order listed.
- **Builds.** Changing the render hooks in `_hooks` makes the project's documents stale;
  changing the add hooks doesn't. A hook that reads a file should say so, with
  `event.inputs.add(path)`, so a change to it makes the document stale too.
- **Live mode.** Changes that a hook makes to watched files don't trigger another refresh.

## Project templates

A project template is a folder that `init` starts a new project from: a house style, add
rules, a letterhead, a document template, a starting data file. `ymproj init --template
FOLDER` uses one.

```text
des/project-template/
  config.yml           # the start of the new project config
  project.yml          # copied into the project
  _des/letterhead.pdf
  _des/note.yml
```

`config.yml` becomes the start of the project config (under its header comment), with
`_data` and `_build` added if it doesn't have them. Every other file is copied into the
project at the same relative path; a file that exists already is kept as it is. In
`config.yml` and the copied text files, `{{ init.project }}` (the folder name as a title:
`riverside-footbridge` becomes `Riverside Footbridge`), `{{ init.folder }}`,
`{{ init.date }}` and `{{ init.author }}` are filled in.

A project template is used once, when the project starts, and the project keeps no link
to it. Paths in `config.yml` are relative to the new project, so the letterhead is
`filepath: _des/letterhead.pdf`. Each project gets its own copy of the files, so it builds
the same way on any machine, and a later change to the template doesn't change projects
already started. What the project goes on using, such as the house style and the
[`_add` rules](#add-rules-add), is ordinary project config once it is copied in.

## In your own application

An application built on ymprint can offer the same commands with its own project
template, document templates and hooks; see [Project commands](custom-applications.md#project-commands) and
[Custom project apps](custom-project-apps.md).
