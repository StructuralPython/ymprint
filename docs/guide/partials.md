# Partial documents — `_include`

Some content gets used again and again: a calculation shown with an `_hc` block followed
by its figure, a standard notes section, a sign-off block. Write it once as a **partial**,
keep it in a library folder (inside the project or outside it), and include it wherever
it's needed:

```yaml
Beam B01:
  - _include:
      path: beam_check
      namespace: b1
      with: {span: 6.0, w: 12.5}
  - "Governing moment: {{ b1.M_f }}"
```

```{image} /_static/snippets/guide-partials-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

## Writing a partial

A partial is an ordinary YAML content file. It may start with two kinds of front matter:

- `_data`: files the partial uses, with paths **relative to the partial**.
- `_vars`: defaults for its parameters.

<!-- snippet: skip a partial; the documents that include it show its output -->
```yaml
# ~/eng-lib/partials/beam_check.yml
_data:
  calc: beam_check.py          # next to this file
_vars:
  span: 6.0
  w: 12.5
  caption: Bending moment diagram
_content:
  - _hc:
      path: calc
  - _matplotfig:
      fig: $fig
      caption: "{{ caption }}"
```

The content goes under `_content` because YAML can't follow front matter (a mapping)
with a bare list. `_content` is only needed then: when a partial has front matter and
its content is a list.

- A partial with no front matter can be a plain list.
- A partial whose content starts with a heading can write the heading directly after
  its front matter (`Moment check:` instead of `_content:`).
- Blocks can also follow the front matter directly, as keys: `_hc:` and `_matplotfig:`
  in the example above could drop the `_content:` line and the `-` in front of each.
  Keys in a mapping must be unique, so a second block of the same kind needs a suffix
  (`_hc_2`), and paragraphs, which can't be keys, still need `_content`.

`_content` works for any content, so use it when in doubt, or when the partial will grow.

This partial has no heading of its own, which is usually the best style. The document
supplies the heading where it includes the partial (`Beam B01:` above), so the partial
fits under any heading. A partial may have headings too (see
[Headings](#partial-headings)).

(describing-a-partial)=
### Describing it

Whoever includes a partial needs to know what to pass it. Describe each parameter with a
comment on its `_vars` key, beside it or on the lines above, and the partial itself with
comments at the top of the file:

<!-- snippet: skip a partial; the documents that include it show its output -->
```yaml
# Bending check for a simply supported beam.
# Gives M_f and util.
_data:
  calc: beam_check.py
_vars:
  span: 6.0          # m, the clear span
  # kN/m, factored
  w: 12.5
_content:
  - _hc:
      path: calc
```

ymprint ignores comments when it renders, but [`ym partial`](#seeing-what-a-partial-takes)
and editors show them. Give every parameter a default in `_vars`, even a placeholder, so
it is listed as a parameter. A name the partial uses without a default is still found: it
is listed as needed, to be given in `with` or set by the document first.

A partial can't use `_doc`, `_style`, `_tablestyle`, `_export` or `_render`. Those
belong to whole documents. Its `_data` can't declare produced data (`from:`).

## Declaring and including it

As with [`_hc` `path`](#block-hc), a document names a partial rather than giving its
path. Declare it once in the project config:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
# project.ymprint.yml
_data:
  beam_check: ../eng-lib/partials/beam_check.yml
```

The entry is the file itself, not `from:`. A `from:` entry names the data a document
*exports* when it is built, so `_include` refuses one and says how to declare the file
instead. To start a new partial and declare it in one step, run
`ymproj add lib/beam_check.yml --partial beam_check` (in YmStudio: **+ New**, then
**Partial**). See [Adding files](starting-a-project.md).

Then include it by name. The short form is `_include: beam_check`. The long form takes
these options:

| Option | Required | Meaning |
| --- | --- | --- |
| `path` | ✅ | The partial's `_data` name, or an absolute path. A relative path is an error. |
| `with` | | Parameters: a mapping of names to values. They override `vars` and the partial's `_vars`. A `$var` value passes the variable's object. |
| `vars` | | A mapping to take parameters from, usually a `$var`. Only the names the partial declares in `_vars` are taken; they override its defaults. See [Parameters from a mapping](#partial-vars). |
| `namespace` | | Run the partial in its own scope, and put the variables it sets under this name afterwards. |

`_include` works as a key (`_include: …`) or as a list item (`- _include: …`), and
`_include_<id>` keeps keys unique within one mapping, as with blocks.

(partial-vars)=
### Parameters from a mapping

A partial with many parameters is tedious to call one `with` value at a time. Give it a
mapping in `vars` instead, and it takes each of its parameters from there:

```yaml
_vars:
  b01:
    v_f: 120.0
    v_r: 210.0
    m_f: 85.0
    m_r: 140.0
    span: 6.0          # not a forces_table parameter: ignored there
Beam B01:
  - _include: {path: forces_table, vars: $b01, with: {v_units: kip}}
```

A value comes from the first of these that has it:

1. `with`
2. `vars`
3. the partial's `_vars` default

Only names the partial declares in `_vars` are taken from the mapping, so one mapping
can feed several partials, and its other keys don't leak into the document. `vars`
must hold a mapping: a `$var` that isn't defined, or holds something else, is an error.
A namespaced include's results are a mapping too, so `vars: $b1` hands one partial's
results to the next.

(seeing-what-a-partial-takes)=
## Seeing what a partial takes

`ym partial` reads a partial, without running it, and prints what it takes and gives:

```text
$ ym partial beam_check
beam_check  /home/me/eng-lib/partials/beam_check.yml
  Bending check for a simply supported beam. Gives M_f and util.

  Parameters (with:)
    span  6.0   m, the clear span
    w     12.5  kN/m, factored

  Needs (give it in with:, or set it in the document first)
    F_y  in _hc (beam_check.py)
    S_x  in _hc (beam_check.py)

  Creates (a namespace include puts these under its name)
    M_f, util

  Its own data: calc
```

- **Parameters** are its `_vars`, with their defaults and the comments that describe them.
- **Needs** are names it uses before it sets them that aren't parameters, data names or
  Python builtins. They are found in `_py` and `_hc` code (inline, or the `.py` file a
  `path:` names), in `{{ }}` and `{% %}` in text, and in `$name` values.
- **Creates** are the names its code sets, imports aside: under a `namespace`, these (and
  the parameters) are what the document gets, as `b1.M_f`.

With no name, `ym partial` lists the partials in the project's `_data`, with the first
comment of each. `--doc DOC` finds names as that document's `_include` would, and `--json`
prints the same for editors and scripts. See [`ym partial`](../reference/cli.md#ym-partial).

The same reading goes into the project's [editor schema](editor-support.md): an editor
suggests the project's partials after `path:`, and each one's parameters, with their
notes and defaults, inside `with:`.

It is a reading, not a run, so code that makes names at run time (`exec`,
`globals()[name] = ...`, a star import) can hide them. The render has the last word.

## What the partial sees

While a partial is built:

- Relative paths in it (`_img`, `_loadjson`, `_dumpjson`, links) resolve against the
  **partial's** folder.
- Its own `_data` names are available, on top of the project's: in Jinja, in `_py`
  and `_hc` code, as `$name`, to `_hc` `path:`, and to `ym.path()`.
- The active [text style](#block-textstyle) carries into the partial. A `_textstyle`
  inside the partial applies only within the partial.

Partials can include other partials. A partial that includes itself, directly or
through others, is an error that shows the whole chain.

## Scope: shared or namespaced

**Without `namespace`**, the partial runs in the document's variables, the same as if
its content were pasted in. Its `_vars` fill in names the document hasn't set, then its
`with` parameters are set, and whatever it computes stays in the document afterwards.
Including the same partial twice overwrites the first include's values.

**With `namespace`**, the partial runs in a copy of the document's variables, with its
`_vars` and then its `with` parameters applied on top. Afterwards, the names it created
or changed (its parameters included) are put under the namespace, and the document's
other variables are left as they were:

```yaml
Beam B01:
  - _include: {path: beam_check, namespace: b1, with: {span: 6.0}}
Beam B02:
  - _include: {path: beam_check, namespace: b2, with: {span: 4.5}}
Summary: "B01: {{ b1.M_f }}, B02: {{ b2.M_f }}"
```

```{image} /_static/snippets/guide-partials-6.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

The copy is shallow. A partial that changes an object it got from the document (for
example by appending to a list) changes the document's object too. To give a partial a
value, pass it in `with`.

(partial-headings)=
## Headings

A partial's content is built where the `_include` is, at the current heading level.
Its first heading becomes a sub-heading of the heading that holds the `_include`:

```yaml
Calculations:          # h1
  - Beam B01:          # h2
    - _include: beam_check   # a heading in the partial is h3
```

```{image} /_static/snippets/guide-partials-7.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

So the same partial fits at any depth. See [Heading levels](#heading-levels). Heading
comments in an `_hc` calculation continue the same way (see
[Calc headings](../reference/blocks.md#calc-headings)).

(blocks-made-from-partials)=
## Blocks made from partials

A partial used in many documents can become a block of its own: `_beamcheck` in place of
`_include: beam_check`. Its `_vars` become the block's fields, so an editor offers each
one with its default and note, and a misspelt name is an error rather than ignored.
Name it in the project config's `_blocks`, by the partial's `_data` name:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
# project.ymprint.yml
_data:
  beam_check: partials/beam_check.yml
_blocks:
  _beamcheck: beam_check
```

`ymproj block partials/beam_check.yml` writes both entries (`--code` picks another code).
In YmStudio, **Use as block** on a partial in the project pane does the same. Then use it
as any block:

```yaml
Beam B01:
  - _beamcheck_b1:
      span: 7.5
      w: 14.2
  - "The block's moment, as computed: {{ b1.M_f }}"
```

```{image} /_static/snippets/guide-partials-9.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

How the partial becomes a block:

| In the partial | In the block |
| --- | --- |
| each `_vars` name | a field |
| its default | the field's default. With no default (`w: ~`), the field is required. |
| its comment (`# kN/m, the factored load`) | the field's description, shown by editors |
| the comment at the top of the file | the block's description |
| its content | what the block renders, at the block's heading level and text style |

A block always runs in its own scope, like an `_include` with a `namespace`. Its id is
the namespace: after `_beamcheck_b1`, the names the partial created are `b1.M_f` and so
on. Without an id (`_beamcheck: …`), they are dropped, so two blocks never overwrite each
other's names. The id must be a valid name: `_beamcheck_b1`, not `_beamcheck_1`.

- `vars:` takes the parameters from a mapping, as `_include`'s does
  ([Parameters from a mapping](#partial-vars)), and values written beside it win:
  `_beamcheck_b2: {vars: $b02, w: 10}`. So a partial with a parameter named `vars` can't
  be a block.
- A block with nothing under it (`- _beamcheck_b3:`) takes every default.
- Values aren't checked against the default's type, so `span: $L` works when `L` is a
  units quantity. The schema still gives the type to editors.
- A block's code can't be one that ymprint or an installed plugin already has.
- If the partial is missing, only the documents that use the block fail.
- `ym schema --project` and the project's schema file include the blocks.

`_blocks` belongs in the project config. A document can't declare blocks.

(choices-in-a-partial-block)=
### Choices in a partial block

A partial block's fields can offer only the values that fit the fields picked before
them, as a [`tree_choices`](custom-applications.md#ready-made-choices-from-nested-data)
block does in Python. Put the nested data under `_choices`, or name a file of it
(relative to the partial):

<!-- snippet: skip a partial; it draws nothing on its own -->
```yaml
# partials/address.yml
# A mailing address.
_vars:
  country: ""
  region: ""
  city: ""
_choices: places.yml
_choices_labels:
  region: {BC: British Columbia, ON: Ontario, WA: Washington}
_content:
  - "{{ city }}, {{ region }}, {{ country }}"
```

- `_choices` alternates field names and their choices: `country`, then each country,
  then `region` under it, and so on. A choice can have several fields under it.
- `_choices_labels` is optional. For each field, it maps a stored value to the label
  an editor shows, or names a file of that mapping.
- The fields in `_choices` must be `_vars` names.
- In YmStudio, each of those fields becomes a list on the card that narrows as you pick.
  At render, a value that isn't one of its choices is an error naming the choices.
- A problem in `_choices` is reported where the block is used, not when the partial is
  included with `_include`, which ignores `_choices`.

### Sharing blocks across projects

A plugin package can ship partials as blocks for every project that installs it. Make
each one with `partial_block` and name it under the `ymprint.blocks` entry point, as any
[plugin block](../reference/api.md#plugin-blocks):

```python
# my_checks/blocks.py
from importlib.resources import files
from ymprint import partial_block

beam_check = partial_block(files("my_checks") / "beam_check.yml", code="_beamcheck")
```

```toml
[project.entry-points."ymprint.blocks"]
_beamcheck = "my_checks.blocks:beam_check"
```

An application can register one too: `app.register_block("_beamcheck", partial_block(path))`.

## `ym live` and `ym build`

The partial and every file it reads (its `_data`, JSON, images, `_hc` `.py` files) are
inputs of the document, whether it is included or used as a block. `ym live` re-renders when any of them changes, and `ym build`
rebuilds the document.
