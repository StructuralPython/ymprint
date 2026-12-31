# Custom applications

YMPrint can be the engine for your own document tool: a calc-sheet generator, an
inspection-report app, a letter writer. You define the tool as an instance of the
`Ymprint` class. The instance holds:

- **blocks**: YMPrint's built-in blocks plus your own;
- **render hooks**: your code that runs before, during and after every render;
- **a house style**: a config file bundled with your application;
- **a CLI**: its own `convert` and `live` commands.

`ym` itself is just the default `Ymprint` instance.

## A minimal application

```python
# calcsheet/__init__.py
from pathlib import Path

from reportlab.platypus import Paragraph
from ymprint import RenderEvent, Ymprint

HERE = Path(__file__).parent

app = Ymprint(name="calcsheet", config_path=HERE / "config")


@app.block("_beam")
def beam_block(block_key, block_value, context):
    """Renders `_beam: {span: 6.0, load: 12.5}` as a one-line summary."""
    style = context["styles"]["rl"]["_style"]["body"]
    span, load = block_value["span"], block_value["load"]
    moment = load * span**2 / 8
    return [Paragraph(f"Span {span} m, w = {load} kN/m: M = {moment:.1f} kNm", style)]


@app.before_render
def load_project(event: RenderEvent) -> None:
    event.vars["project"] = {"name": "Riverside Footbridge", "number": "P-1042"}


@app.after_render
def announce(event: RenderEvent) -> None:
    print(f"Wrote {event.destination}")


cli = app.cli()
```

Expose the CLI as a console script in your package's `pyproject.toml`:

```toml
[project.scripts]
calcsheet = "calcsheet:cli"
```

Your users then get the same commands as `ym`, with your blocks, hooks and house style:

```bash
calcsheet convert beam-B1.yml
calcsheet live beam-B1.yml
```

<!-- snippet: skip needs the custom application on this page (its _beam block and project variables) -->
```yaml
# beam-B1.yml
"{{project.name}} ({{project.number}})":
  - Beam B1:
      _beam:
        span: 6.0
        load: 12.5
```

## Blocks

Register a block with the `@app.block(code)` decorator or with
`app.register_block(code, convert)`. A block code is an underscore followed by
letters and digits, such as `_beam`. A second underscore can't be part of the code,
because in documents it separates the code from an optional id: `_beam_b1` and
`_beam_b2` are both `_beam` blocks (see [Block syntax](../reference/blocks.md#block-syntax)).

The converter is called as `convert(block_key, block_value, context)` and returns a
list of ReportLab flowables:

| Argument | Contents |
| --- | --- |
| `block_key` | The key as written, e.g. `_beam_b1`. `ymprint.parse_block_key(block_key)` returns `("_beam", "b1")`. |
| `block_value` | The data under the key, with any `$VAR` values already replaced by the variable's Python object. |
| `context` | The render state: `styles`, `frames`, `vars`, `base_dir`, `blocks` and more. Use `ymprint.blocks.content_box(context)` for the width and height available to your block. |

Two helpers read the context for you:

- `ymprint.blocks.content_box(context)`: the width and height available to your block.
- `ymprint.blocks.section(context)`: where the block sits in the document, as
  `{"level": …, "text_style": …}`. `level` is the level a heading written at the
  block's position would get (1 for h1), and `text_style` is the active
  [text style](#block-textstyle) family. A block that renders
  headings of its own should start them at `level`, using the family's ReportLab
  styles, `context["styles"]["families"][text_style]["rl"]` (`h1` to `h6`, `body`).

To put a heading your block renders into the PDF's bookmarks, mark it with
`ymprint.outline.mark_outline(flowable, level)`:

```python
from reportlab.platypus import Paragraph
from ymprint.blocks import section
from ymprint.outline import heading_style_name, mark_outline

@app.block("_beam")
def beam_block(block_key, block_value, context):
    where = section(context)
    sheet = context["styles"]["families"][where["text_style"]]["rl"]
    title = Paragraph(block_value["mark"], sheet[heading_style_name(where["level"])])
    return [mark_outline(title, where["level"]), ...]
```

Give your converter a docstring: [`_help: _beam`](../reference/blocks.md#block-help)
shows it, and the first line is the block's entry in the `_help` block list.

### Declaring a block's value

Pass `schema=` a [Pydantic](https://docs.pydantic.dev/) model to declare what the block's
value looks like:

```python
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class BeamParams(BaseModel):
    model_config = ConfigDict(extra="forbid")   # flag fields the model doesn't have

    span: float = Field(description="Span in metres.")
    load: float = Field(description="Uniform load in kN/m.")
    support: Literal["simple", "fixed"] = "simple"


@app.block("_beam", schema=BeamParams)
def beam_block(block_key, block_value: BeamParams, context):
    """A one-line beam summary."""
    moment = block_value.load * block_value.span**2 / 8
    ...
```

YMPrint then validates each `_beam` value, after `$var` values are substituted, and
calls the converter with a `BeamParams` instance instead of the raw mapping. A value that
doesn't fit stops the render with an error that lists every problem:

```text
Block '_beam_b1' has 2 problems in its value:
  - span: Input should be a valid number, unable to parse string as a number (got 'six')
  - load: Field required
```

Any type Pydantic validates works as a schema: a model, a `TypedDict`, a dataclass, or
a plain type such as `float` for a block whose value is a number.

The text fields of a model, or a plain `str` schema, may use `{{ }}` templates: ymprint
renders them with the document's variables after validating, so the converter gets
`"Span 6.0 m"` for `label: "Span {{ beam.span }} m"`. A field typed `str` is text,
including inside `Optional`, unions, lists and mappings, and in nested models. Mark a field
that must keep its braces, such as code, or text the block renders itself, with
`Verbatim`:

```python
from typing import Annotated
from ymprint.blocks.templating import Verbatim

class ScriptParams(BaseModel):
    code: Annotated[str, Verbatim()]          # passed as written
    title: str = ""                           # {{ }} rendered
```

A block without a schema gets its value as written. The schema also
describes the block in the application's [document schema](#document-schema), and
[`_help: _beam`](../reference/blocks.md#block-help) lists its fields under the
docstring: each field's `description`, whether it's required, and its default. A plugin
block declares one with the attribute `beam_block.ym_schema = BeamParams` (see
[Installed blocks](../reference/api.md#plugin-blocks)).

### Choices that depend on other fields

A field can offer a list of values that depends on the fields set before it: a
region list for the chosen country, the sizes a chosen product comes in, the rooms on a
chosen floor. Pass `choices=` a function that takes the block's value, as written, and
returns the values each field may take:

```python
from typing import Optional

REGIONS = {
    "Canada": [("AB", "Alberta"), ("BC", "British Columbia"), ("ON", "Ontario")],
    "United States": [("CA", "California"), ("WA", "Washington")],
}

class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: Optional[str] = None
    region: Optional[str] = None
    street: str = ""

def address_choices(value: dict) -> dict:
    out = {"country": list(REGIONS)}
    if value.get("country") in REGIONS:
        out["region"] = [{"value": code, "label": name} for code, name in REGIONS[value["country"]]]
    else:
        out["region"] = {"choices": [], "note": "Pick a country first"}
    return out


@app.block("_address", schema=Address, choices=address_choices)
def address_block(block_key, block_value: Address, context):
    ...
```

For each field it names, the function gives a list of values, each one plain or
`{"value": ..., "label": ...}` (the label is what an editor shows), or
`{"choices": [], "note": "..."}` for a field that has nothing to pick yet, and why. A
field it doesn't name isn't narrowed: its schema alone applies.

- **In an editor:** [YmStudio](editor-support.md) asks for the choices each time a field
  of the card changes, and shows each narrowed field as a list of those values only. A
  value that an earlier change has left out is marked on the card.
- **At render:** ymprint calls the same function with the value (after `$var`
  substitution) and stops with an error naming the choices when a field holds
  something else:

  ```text
  Block '_address': region: 'BC' isn't one of its choices: California, Washington.
  ```

(ready-made-choices-from-nested-data)=
#### Ready-made: choices from nested data

When each list follows from the picks above it, the function doesn't need writing.
`tree_choices` makes one from nested data in a file (or a mapping):

```python
from ymprint.choices import tree_choices

@app.block("_address", schema=Address, choices=tree_choices("places.yml"))
def address_block(block_key, block_value: Address, context):
    ...
```

<!-- snippet: skip data for tree_choices; it draws nothing -->
```yaml
# places.yml
country:
  Canada:
    region:
      British Columbia:
        city: [Vancouver, Victoria, Kelowna]
        business_unit: &units [Sales, Service]
      Ontario:
        city: [Toronto, Ottawa]
        business_unit: *units
  United States:
    region:
      Washington:
        city: [Seattle, Spokane]
```

The data alternates field names and their choices. There are no other keys:

- Under a field, each key is one of its choices. A plain list is choices with nothing
  under them.
- Under a choice, each key is a field that depends on it. A choice can have several
  (`city` and `business_unit` above).
- A field lists the choices under whatever is picked above it. Until that's picked, it
  has none, and the card says what to pick first (`Pick the country, then the region.`).
  A field that the picked branch doesn't have has none for it (`There are none for
  Washington.`).
- What the data holds is what gets written and shown. To store a short code and show a
  name, pass labels by field: `tree_choices("places.yml", labels={"region":
  "regions.yml"})`, where `regions.yml` maps `BC: British Columbia`. A mapping works in
  place of either file.
- Lists shared by several branches can use YAML anchors (`&units`, `*units`).

A file name is looked for in the project's root, then in the document's folder, and the
file is read again whenever it changes. The field names must be fields of the block's
schema. A choices function that names a field the block doesn't have is an error.
A partial used as a block can declare the same data with
[`_choices`](partials.md#choices-in-a-partial-block).

#### How values match

Values match a choice when they're equal or read the same, so `14` matches `"14"`. An
empty value (`""` or `~`) is not picked yet, so it is never wrong.
To read choices from the project's files, take a second argument: a
`ymprint.choices.ChoicesContext`, with the document's folder (`base_dir`) and the
project's root (`project_root`). A plugin block sets the attribute
`address_block.ym_choices = address_choices`. The function runs each time a field
changes in the editor, so keep it quick: read files once and keep what you read.

Each application starts from its own **copy** of the built-in blocks, so blocks you
register never leak into `ym` or into another application. To replace a built-in
block, pass `override=True`. Registering a code that already exists otherwise raises
`BlockExistsError`. To start with no blocks at all, use `Ymprint(builtin_blocks=False)`.

Blocks from installed packages (see [Installed blocks](../reference/api.md#plugin-blocks))
are added at render time for codes your application doesn't have, so a block you
register always wins over a plugin's. To render only your own blocks, use
`Ymprint(plugin_blocks=False)`.

To share a block with every ymprint user, not only your application's, publish it
in the `ymprint.blocks` entry-point group of your package:

```toml
[project.entry-points."ymprint.blocks"]
_beam = "calcsheet.blocks:beam_block"
```

## Render hooks

Hooks registered here belong to your application. To give a project's documents hooks that
also run with plain `ym`, name them in the [project config](starting-a-project.md#project-hooks-hooks).

Hooks run on **every** render: `convert`, `live` (each refresh) and `app.render()`.
Register them with decorators. Several hooks at the same stage run in registration
order.

| Hook | Signature | Runs | If it raises |
| --- | --- | --- | --- |
| `@app.before_render` | `fn(event)` | Before the document is read | The render is skipped |
| `@app.on_context` | `fn(event, context)` | After config is loaded and the context built, before content is rendered. Style changes made here take effect | The render is skipped |
| `@app.after_render` | `fn(event)` | After the PDF is written | — (the PDF already exists) |

`after_render` only runs when the PDF was written. If the document has an error, it
does not run.

### The `RenderEvent`

| Attribute | Meaning |
| --- | --- |
| `app` | The `Ymprint` application doing the render. |
| `source` | The document file, or `None` when the document was passed as a dict. |
| `destination` | The document's target PDF. |
| `output` | Where the PDF is actually written when not `destination` (live mode's local preview when the destination is locked); otherwise `None`. `output_path` gives whichever applies. |
| `base_dir` | Where relative paths in the document resolve (images, `_loadjson`, backgrounds). |
| `config_paths` | The config layers in effect, lowest priority first. |
| `trigger` | In live mode, the watched file whose change caused this render; otherwise `None`. |
| `initial` | `True` when `trigger` is `None`. |
| `mode` | `"convert"`, `"live"`, `"build"` or `"api"`. |
| `vars` | Variables merged **over** the document's `_vars`. Fill it in `before_render` to feed data in. |
| `warnings` | Set by the render: things the author should know that didn't stop it, such as a [`_help`](../reference/blocks.md#block-help) block left in the document. `ym convert` prints them. |

### Feeding data into a document

`event.vars` is how an application supplies data without writing files. Everything in it
is available to `{{var}}` templating, `$var` block arguments and `_py` blocks, and it takes
precedence over the document's own `_vars`:

```python
@app.before_render
def load_design_data(event):
    event.vars["loads"] = read_load_table(event.base_dir / "loads.xlsx")
```

A `before_render` hook can also regenerate the document or its inputs on disk. In live
mode, changes that hooks make to watched files don't trigger another refresh.

### Working with the context

`on_context` receives the full render context. You can change it in place:

- `context["vars"]`: the merged variables (the document's `_vars` plus `event.vars`). `_py` and `_loadjson` blocks add to them as the content renders;
- `context["content"]`: the document content that is about to be rendered;
- `context["frames"]`: the content boxes that blocks size themselves against;
- `context["styles"]["ymprint"]` and `context["tablestyles"]["ymprint"]`: the text and
  table style models, after all config layers have been merged.

```python
@app.on_context
def stamp_revision(event, context):
    context["vars"]["revision"] = git_describe(event.base_dir)
```

#### Changing styles

Change the style **models**, either by setting attributes or by replacing a model.
YMPrint rebuilds the ReportLab styles from them after your `on_context` hooks run, so the
changes apply to the whole document. Headings scale with the body size, as they do in
config:

```python
@app.on_context
def draft_styles(event, context):
    styles = context["styles"]["ymprint"]
    styles.body.size = 11
    styles.headings.color = "#888888"
    styles.styles["note"] = {"body": {"size": 8}}        # named style, sparse like in config
    context["tablestyles"]["ymprint"].headers.text.color = "#ff0000"
```

To replace a model, validate a new one:
`context["styles"]["ymprint"] = ReportStyles.model_validate(data)`, where `ReportStyles`
is imported from `ymprint.config`. Attribute assignments are not validated, so a wrong
type only fails later, when the styles are rebuilt.

`context["styles"]["yaml"]` and `context["tablestyles"]["yaml"]` hold the config as it was
loaded. They are not read back, so editing them has no effect.

For a fixed house style, prefer the [application config](#house-style-the-application-config).
`on_context` is for styling that depends on the render, such as a "DRAFT" look from a
flag in `event.vars`.

### Errors in hooks

If a hook raises, the error is wrapped in `RenderCallbackError` (with `.stage`, `.callback`
and `.original`). `convert` shows it in an error panel and exits with code 1. `live` shows
it in the live panel and keeps watching. If your hook detects a problem in the user's
input, raise `ymprint.errors.YmprintAuthoringError` instead: it passes through unwrapped
and is reported like any other error in the document.

Hooks are called with the event (and context) only. To pass extra arguments, bind them
with `functools.partial` or a closure. For state that persists between live refreshes,
register an instance of a class with `__call__`.

## House style: the application config

`Ymprint(config_path=...)` takes a config file or a directory containing one. It is layered
between YMPrint's defaults and the user's config, and each layer only overrides the keys
it sets:

```text
ymprint defaults  ─►  app config  ─►  *.ymprint.yml near the document  ─►  --config-dir  ─►  document front matter
   (lowest)                                                                                      (highest)
```

A background with `relative-to: config` resolves against the directory of **the config
file that defines it**. So letterhead PDFs shipped next to your application's config keep
working when a user adds their own `*.ymprint.yml`.

## Rendering from Python

```python
app.render("beam-B1.yml")                          # -> beam-B1.pdf
app.render("beam-B1.yml", "out/B1.pdf", "site-config/")

# A document you build in code:
doc = {"Beam B1": [{"_beam": {"span": 6.0, "load": 12.5}}]}
app.render(doc, "B1.pdf", base_dir=job_dir)

app.live("beam-B1.yml", watch=["loads.xlsx"])      # blocks until Ctrl+C
```

`render()` returns the `RenderEvent`. When the source is a dict, `destination` is
required, and relative paths resolve against `base_dir` (by default, the current
directory). The dict you pass is not modified. Live mode needs a file to watch.

`Ymprint(starter_document=...)` sets the document that `live` offers to create when the
source file doesn't exist. `{title}` in it is replaced with the file name.

(document-schema)=
## Document schema

`calcsheet schema` (like `ym schema`) prints a [JSON Schema](https://json-schema.org/) for
the application's documents. Editors that understand JSON Schema use it to check a
document as it is written and to suggest blocks and their fields. From Python, it is
`app.json_schema()`.

```bash
calcsheet schema -o calcsheet.schema.json
calcsheet schema --sources        # also list where each block's schema came from
```

The set of blocks depends on the application and on the plugins installed, so the
schema is generated, not shipped: regenerate it after installing or updating a plugin.
Generating it imports each installed plugin to read its blocks' schemas.

What the schema knows about each block's value:

- **A declared schema** (`schema=` or `ym_schema`): its fields, their types and
  descriptions, which are required, and the allowed values. Every built-in block
  declares one, except `_help`, which shows any value.
- **Any other block**: its docstring, as a description. Its value isn't checked.

Every value may also be a `$var` reference, as in a document. A key that starts with an
underscore must be a known block, so a typo such as `_tabel` is flagged. Headings and
text are free.

The schema is written so that a mistake gets one error, about the field that's wrong:
`span: six` reads "'six' is not of type 'number'", and a missing field "'load' is a
required property". In VS Code, an unknown block key says it isn't a block and lists the
blocks there are, and a deprecated name such as `src` is struck through.

In a project, `calcsheet add` points each new document at `calcsheet.schema.json` for you.
See [Editor support](editor-support.md) for setting up VS Code and other editors.

## Adding commands

`app.cli()` returns a regular [Typer](https://typer.tiangolo.com/) app, so you can add your
own commands next to `convert` and `live`:

```python
cli = app.cli()

@cli.command()
def batch(folder: str):
    """Render every calc sheet in FOLDER."""
    for path in sorted(Path(folder).glob("*.yml")):
        app.render(path, mode="convert")
```

## Project commands

`app.project_cli()` returns the [`ymproj`](starting-a-project.md) commands (`init`, `add`,
`list`, `remove`, `rename`, `edit` and `schema`) for your application, together with
`convert`, `live`, `build`, `graph` and `schema`, so one command does both: `calcsheet add`,
`calcsheet build`. Both sets have a `schema`, so the project one is `project-schema` here:
`calcsheet schema` prints the document schema, and `calcsheet project-schema` points the
project's documents at it. New
projects start from the application's [project template](starting-a-project.md#project-templates)
(`Ymprint(project_template=...)`), and new documents from its templates. Point a console script at it:

```toml
[project.scripts]
calcsheet = "calcsheet:cli"     # cli = app.project_cli()
```

`project_cli()` names the Typer app after the application; `project_cli(name="...")`
chooses another name, and `render_commands=False` leaves out the render commands. Like
`cli()`, it returns a plain Typer app, so you can add commands to it.

An application for projects should make projects that `ym build` builds the same way.
`project_cli()` warns when it can't: when the application has its own config, render hooks
or blocks of its own. See [Custom project apps](custom-project-apps.md).

### Add hooks

Three hooks shape what `add` writes. Each receives an `AddEvent`:

```python
from ymprint import Ymprint

app = Ymprint(name="calcsheet")

@app.before_add
def calcs_folder(event):
    """Put new calc sheets in calcs/, and refuse names with spaces."""
    if " " in event.path.name:
        event.cancel("Calc sheet names can't have spaces.")
    if event.kind == "document" and event.role is None:
        event.path = event.project_root / "calcs" / event.path.name
    event.vars["engineer"] = "C. Ferster"

@app.add_template
def calc_sheet(event):
    """New documents start as a calc sheet; anything else gets the built-in template."""
    if event.kind == "document" and event.role is None:
        return f"_vars:\n  engineer: {event.vars['engineer']}\n{event.vars['title']}:\n  - Design basis.\n"
    return None

@app.after_add
def announce(event):
    print(f"New calc sheet: {event.path} ({len(event.text.splitlines())} lines)")
```

- **`before_add`** runs before anything is written. It can change `event.path` and
  `event.vars`, or call `event.cancel(reason)` to stop the add.
- **`add_template`** hooks give the new file's text. They are tried in order, and the
  first to return text wins. If none does, the built-in template is used.
- **`after_add`** runs once the file is written and registered. `event.text` holds what
  was written.

| `AddEvent` attribute | Meaning |
| --- | --- |
| `app`, `project_root`, `config_path` | The application and the project being added to. |
| `path` | The new file. `before_add` may change it. |
| `kind` | `"document"` (`.yml`), `"script"` (`.py`) or `"data"` (with `--data`). |
| `data_name`, `role` | The `--data`/`--from`/`--partial` name, and `"data"`, `"from"`, `"partial"` or `None`. |
| `notes` | Whether `--notes` was given. |
| `vars` | Template variables: `title` (from the file name), `data_name`, `date`, `author`, `n` and `name` under [`_add` rules](starting-a-project.md#add-rules-add), and any a hook adds. |
| `text` | The file's text, once the template step has run. |
| `cancel(reason)` | Stops the add; nothing is written. |

The same logic is available from Python, without prompts, in `ymprint.scaffold`:
`init_project(folder, template=...)`, `start_project(folder, template=...)` (which also says what the template copied), `add_file(app, config_path, path, data_name=..., role=...)`,
`remove_file(app, config_path, path)` and `list_project(app, config_path)`.
