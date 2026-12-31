# Python API reference

The public API is importable from the top-level package:

```python
from ymprint import (
    Ymprint, default_app,
    RenderEvent, RenderCallbackError,
    BlockRegistry, BlockExistsError, parse_block_key,
    register_loader, register_serializer, register_decoder, RenderRun,
)
```

For a walkthrough, see [Custom applications](../guide/custom-applications.md).

## `Ymprint`

```python
Ymprint(
    name: str = "ym",
    *,
    config_path: str | Path | None = None,
    builtin_blocks: bool = True,
    plugin_blocks: bool = True,
    starter_document: str = STARTER_DOCUMENT,
)
```

| Parameter | Meaning |
| --- | --- |
| `name` | The application's name, used as its CLI name. |
| `config_path` | The application's config file or directory (house style). Layered above YMPrint's defaults and below the user's config. |
| `builtin_blocks` | Start from a copy of the built-in blocks (`True`) or an empty registry (`False`). |
| `plugin_blocks` | Also render the blocks of [installed packages](#plugin-blocks) (`True`), for codes the application doesn't have itself. |
| `starter_document` | The document `live` offers to create when the source doesn't exist. `{title}` is replaced with the file name. |

| Member | Description |
| --- | --- |
| `blocks` | This application's `BlockRegistry`. |
| `register_block(code, convert, *, override=False, schema=None, choices=None)` | Adds a block. `schema` declares its value and `choices` the values its fields may take (see [`BlockRegistry`](#blockregistry)). |
| `@block(code, *, override=False, schema=None, choices=None)` | Decorator form of `register_block`. |
| `render_blocks()` | The blocks a render uses: `blocks`, plus each installed plugin block whose code isn't in `blocks` (with `plugin_blocks=True`). |
| `json_schema()` | A JSON Schema (draft 2020-12) for the application's documents, built from `render_blocks()`. See [Document schema](../guide/custom-applications.md#document-schema). |
| `@before_render` | Registers `fn(event)` to run before every render. |
| `@on_context` | Registers `fn(event, context)` to run after the context is built, before content is rendered. Changes to the style models in `context` take effect. |
| `@after_render` | Registers `fn(event)` to run after every render that wrote the PDF. |
| `render(source, destination=None, config_path=None, *, base_dir=None, discover_config=True, trigger=None, mode="api", project_root=None, vars=None, params=None, text=None)` | Renders a path or dict to a PDF, once; returns the `RenderEvent`. `text` renders that text as if it were the file at the path (an editor's unsaved changes). |
| `render_all(source, config_path=None, *, destination=None, only=None, discover_config=True, mode="api")` | Renders a document as its `_render` entry says (once per parameter set); returns a [`RenderRun`](#render-all). |
| `instances(source, config_path=None, *, only=None, discover_config=True)` | The renders `render_all` would make, as `Instance(params, destination, key)`s. |
| `live(source, destination=None, config_path=None, *, watch=(), vars=None, only=None, viewer=True)` | Runs live mode; blocks until Ctrl+C and returns an exit code. `viewer=False` skips Okular. |
| `config_layers(base_dir, config_path=None, discover_config=True)` | The config layers a render would use, lowest priority first. |
| `project_root(base_dir, discover_config=True)` | The project root for a document in `base_dir`. |
| `cli()` | Returns a new Typer app with `convert`, `live`, `daemon`, `build`, `graph` and `schema` commands. |

### `render()` arguments

| Argument | Meaning |
| --- | --- |
| `source` | A YAML document path, or the document as a `dict` (not modified). |
| `destination` | Output PDF. Defaults to the source path with `.pdf`; **required** for a dict source. |
| `config_path` | An explicit config file or directory (or a sequence of them, lowest priority first). The highest-priority config layer. |
| `base_dir` | Where relative paths in the document resolve. Defaults to the source's directory, or the current directory for a dict. |
| `discover_config` | Search `base_dir` and its parents for a `*.ymprint.yml`. |
| `trigger`, `mode` | Passed through to the hooks on the `RenderEvent`. |
| `project_root` | `ym.project_root` in the document. Defaults to the directory of the discovered `*.ymprint.yml`, else `base_dir`. |
| `vars` | Variables layered over the document's `_vars` (they win). |
| `params` | The parameter set this render is for: `ym.params` and `RenderEvent.params`. |

(render-all)=
### `render_all()` and `RenderRun`

`render_all` renders a document as its [`_render`](../guide/parameterized-documents.md)
entry in the project config says. With a `for_each`, the document is read once and
rendered once per parameter set; a failing set doesn't stop the others. Without one, it
renders once (to the entry's `output`, `destination`, or next to the source) and errors
propagate as from `render()`.

| `RenderRun` field | Meaning |
| --- | --- |
| `source` | The document. |
| `spec` | Its `_render` entry, or `None`. |
| `instances` | The renders attempted: `Instance(params, destination, key)`. |
| `results` | The `RenderEvent` of each render that succeeded. |
| `failures` | `RenderFailure(instance, error)` for each that failed; `describe()` gives a one-line summary. |
| `inputs` | Every file read, by `for_each` and by the renders (data, images, backgrounds). |
| `keys` | The key of each result, in order. |
| `exports` | The document's [exports](../guide/document-exports.md): its `_export` values, or `{key: values}` per parameter set. `None` without `_export`. |
| `written` | The export files written to the `_data` entries that name the document in `from:`. |
| `notes` | Why exports were not written, when they weren't. |
| `ok` | `True` when nothing failed. |

## `default_app`

The `Ymprint` instance behind the `ym` command. `ymprint.report_reader.load_report(src,
dest, config, vars=None)` renders with it, using exactly the config given (no discovery),
and returns the `RenderEvent`.

## `RenderEvent`

A dataclass passed to every hook. Its fields are `app`, `source`, `destination`,
`base_dir`, `config_paths`, `trigger`, `mode`, `vars`, `params` and `project_root`, plus the
`initial` property. After the content is rendered, `inputs` holds the files the document
read (its [`_data`](../guide/data-sources.md) sources, `_loadjson` files, `_img` images and
PDF backgrounds), and `exports` holds its [`_export`](../guide/document-exports.md) values
(or `None`). `pdf` is the PDF written. An exception raised by a render carries its event as
`render_event`, with `inputs` holding the files read before it failed.
See [The RenderEvent](../guide/custom-applications.md#the-renderevent).

## `ymprint.live_session.LiveSession`

The part of live mode that renders, without a terminal or a viewer. `ym live` draws its
panel over one; `ym daemon` drives one per document. Use it to build your own live
preview.

```python
from ymprint import default_app
from ymprint.live_session import LiveSession

session = LiveSession(default_app, "report.yml")    # destination, config_path, watch=, vars=, params=
result = session.render()                          # never raises for a failed render; text=... for unsaved text
print(result.ok, result.pdf, result.seconds, result.error)
for changed in session.poll():                     # files changed since the last poll
    session.render(trigger=changed)
session.close()                                    # saves a locked destination's preview copy
```

`LiveResult` has `ok`, `error`, `pdf` (the file written: the destination, or the local
preview copy while the destination is locked), `destination`, `trigger`, `seconds`,
`locked`, `inputs` (the files the render read), `warnings` and `event` (the
[`RenderEvent`](#renderevent)).

## `RenderCallbackError`

Raised by `render()` when a hook raises anything other than a `YmprintAuthoringError`.

| Attribute | Meaning |
| --- | --- |
| `stage` | `"before_render"`, `"on_context"` or `"after_render"`. |
| `callback` | The hook that raised. |
| `original` | The original exception. |

## `BlockRegistry`

A mapping of block codes to converter functions.

| Member | Description |
| --- | --- |
| `register(code, convert, *, override=False, schema=None, choices=None)` | Adds a block. Raises `ValueError` for an invalid or reserved code, and `BlockExistsError` for a duplicate unless `override=True`. |
| `@block(code, *, override=False, schema=None, choices=None)` | Decorator form of `register`. |
| `get(code)` | The converter for `code`, or `None`. |
| `codes()` | The registered codes. |
| `copy()` | An independent copy. |
| `code in registry`, `len(registry)` | Membership and size. |

A converter has the signature `convert(block_key, block_value, context) -> list[Flowable]`.

Two attributes on a converter change how it is called:

| Attribute | Effect |
| --- | --- |
| `convert.ym_schema = Model` | Declares the value's shape: a Pydantic model or any type Pydantic validates. The value is validated after `$var` substitution and passed as the validated value (a `Model` instance); a mismatch raises a `BlockError` listing each problem. It also feeds `Ymprint.json_schema()`. `schema=` on `register` sets it. |
| `convert.ym_choices = fn` | The values each field may take, given the others: `fn(value)` or `fn(value, where)` returns `{field: [values]}` (see [Choices that depend on other fields](../guide/custom-applications.md#choices-that-depend-on-other-fields)). A render checks each field against them; editors ask for them through the daemon's `choices` request. The block's schema gets `"x-ym-choices": true`. `choices=` on `register` sets it. |
| `convert.raw_value = True` | The value is passed as written, without `$var` substitution. |

`ymprint.choices.tree_choices(source, *, labels=None)` returns a ready-made choices
function from nested data: `source` is a file name (looked for in the project's root,
then the document's folder), a path, or a mapping. `labels` maps a field to
`{value: label}` or to a file of it. Data in the wrong shape raises
`ymprint.choice_tree.ChoicesDataError` (a `ValueError`) naming where. See
[Ready-made: choices from nested data](../guide/custom-applications.md#ready-made-choices-from-nested-data).

Reserved codes, which are handled by YMPrint itself: `_ul`, `_ol`, `_textstyle`, `_slide`,
`_frame`, `_vars`, `_style`, `_doc`, `_tablestyle`, `_data`, `_export`.

## `parse_block_key(key)`

Splits a document key into `(code, id)`, or returns `None` if it isn't block-shaped:

```python
parse_block_key("_beam_b1")   # ("_beam", "b1")
parse_block_key("_beam")      # ("_beam", None)
parse_block_key("_beamx")     # ("_beamx", None)  — a different code, not `_beam`
parse_block_key("Heading")    # None
```

## Plugins

### `register_loader(name, loader, *, extensions=(), override=False)`

Registers `loader(path) -> data` for [`_data`](../guide/data-sources.md) entries that give
`loader: <name>`. `extensions` (for example `[".toml"]`) makes it the default for files with
those suffixes. The built-in loaders are `yaml` and `json`.

### `register_serializer(type, serializer)`

Registers `serializer(value) -> JSON-native data` for exported values of `type` (and its
subclasses). Later registrations take precedence. Built in: JSON-native types, paths, sets,
and real numbers (including numpy's). Any other object is an error, even one with
`__float__`: a units quantity's `float()` can be a scaled display value, which would be
written as a wrong number.

### `register_decoder(tag, decoder)`

Registers `decoder(mapping) -> value` for JSON mappings tagged `{"$type": tag, ...}`
(`ymprint.exports.TYPE_KEY`). A serializer that returns such a mapping, together with a
decoder for its tag, makes a type round-trip: a document or script reading the data with
[`_data`](../guide/data-sources.md) gets the value back, not a dict. JSON read with the
built-in `json` loader is decoded, and a mapping with an unregistered tag stays a plain dict.

### Installed plugins

A package extends YMPrint when it is installed by naming a setup function in the
`ymprint.plugins` entry-point group. YMPrint calls each setup function once, with no
arguments, before it first needs a loader or serializer; the function registers what the
package provides.

```toml
# the plugin's pyproject.toml
[project.entry-points."ymprint.plugins"]
units = "my_package.ymprint_plugin:setup"
```

```python
# my_package/ymprint_plugin.py
from ymprint import register_loader

def setup():
    register_loader("yaml+units", load_yaml_with_quantities)
```

(plugin-blocks)=
### Installed blocks

A package adds blocks by naming each block's converter in the `ymprint.blocks`
entry-point group. The entry's name is the block code; the leading underscore may be
left out.

```toml
# the plugin's pyproject.toml
[project.entry-points."ymprint.blocks"]
_beam = "beamz9000.ymprint:beam_block"
```

Once the package is installed, `ym` and every other application created with
`plugin_blocks=True` (the default) render `_beam` blocks. The converter has the
usual block signature, `convert(block_key, block_value, context) -> list[Flowable]`.
To declare the block's value, set `beam_block.ym_schema = BeamParams` in the plugin's
module (see [`BlockRegistry`](#blockregistry)).

- **Applications win.** A plugin block never replaces a block the application has,
  built-in or registered. An application that registers the same code itself, e.g.
  with a different converter, keeps its own and gets no `BlockExistsError`.
- **Imported on first use.** The plugin's module is imported the first time a
  document uses the block, so installed plugins don't slow down documents that
  don't use them.
- **Failures stay local.** If the module fails to import, each use of its blocks
  raises a `BlockError` that names the package and the reason. Other blocks render
  as usual.
- **Invalid or clashing codes** are skipped with a warning: a code that isn't
  `_` plus letters and digits, a code ymprint reserves, or a second package
  providing a code another package already provides (the first by distribution name
  is used).

Turn plugin blocks off for an application with `Ymprint(plugin_blocks=False)`.

(installed-hooks)=
### Installed hooks

A package offers hooks by naming each function in the `ymprint.hooks` entry-point group:

```toml
# the plugin's pyproject.toml
[project.entry-points."ymprint.hooks"]
"site_report.carry_over" = "site_report.hooks:carry_over"
```

An installed hook does nothing by itself. It runs for the projects whose config names
it in [`_hooks`](../guide/starting-a-project.md#project-hooks-hooks), with `ym`, `ymproj`
and every other application. Hook functions have the signatures of an application's own
[render hooks](../guide/custom-applications.md#render-hooks) and
[add hooks](../guide/custom-applications.md#add-hooks).

`ymprint.config_hooks.ConfigHookError`, a `YmprintAuthoringError`, is raised for a hook
that isn't installed or can't be loaded, and for an add hook that raises.

## `ymprint.project`

For scripts that are steps of a [project build](../guide/building-projects.md).

| Function | Meaning |
| --- | --- |
| `data(name)` | A fresh copy of data source `name` of the project containing the calling script. |
| `path(name)` | The file data source `name` is read from. |
| `publish(name, value)` | Writes `value` (as JSON, atomically) for data source `name`; the calling script must be named in its `from:`. Returns the file written. |

## `ymprint.partials`

What a partial takes and gives, read without running it, as `ym partial` shows it.

| Function | Meaning |
| --- | --- |
| `describe(path, known=())` | A `PartialInfo` for the partial at `path`: `about`, `params` (`name`, `default`, `note`), `needs` and `creates` (`name`, `where`), `data`, `includes`, `headings`; `to_dict()` gives plain data. `known` are names the document provides, not reported as needed. Raises `IncludeError` for a file that isn't a partial. |
| `catalog_for(start, document=None)` | The data names a document sees: its project's `_data`, then the document's own. |
| `partials_in(catalog)` | `{name: file}` for the names in a catalog that are partials. |

## `ymprint.build.Build`

`Build(app, start=None, *, force=False, dry_run=False, report=None)` is the engine behind
`ym build`. `run(targets=())` returns a `BuildSummary` whose `results` are `StepResult`s
(`step`, `status`, `reasons`, `seconds`, `detail`, `error`, `failures`) in the order the
steps finished; `report(result)` is called as each finishes.
