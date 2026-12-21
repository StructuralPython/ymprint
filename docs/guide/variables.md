# Variables

Document variables let you define values once and reuse them — as text interpolated into
your content, or as data passed into blocks.

## Defining variables — `_vars`

Add a `_vars` mapping to the **root** of your report. Values can be any native YAML type:
string, integer, float, `null`, boolean, list, or mapping.

<!-- snippet: after=@guide-variables-3 -->
```yaml
_vars:
  a: "hello"
  b: true
  c: 23
  d: -0.013
  e: {'key': 'value', 'key2': 'val2'}
  f: ['val1', 'val2']
```

```{image} /_static/snippets/guide-variables-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 398px
```

There are two distinct ways to use a variable: **Jinja interpolation** for display text,
and the **`$var` syntax** for passing objects into blocks.

### Values from data

A `_vars` value with `{{ }}` in it is rendered once, when the document starts, against the
document's [data sources](data-sources.md) and the `_vars` above it. This lets a document
take a value from data under a plain name of its own:

<!-- snippet: skip needs a project with a `project` data source -->
```yaml
_vars:
  name: "{{ project.name }}"
  ref: "{{ project.number }}-{{ note_no }}"
  note_no: DN03
```

Here `name` is a string, filled in from `project.yml`. A value rendered this way is always
a string; to pass an object into a block, use `$var`. Variables given at render time
(`vars=` or a before_render hook) take precedence, and their `_vars` value isn't rendered.
This is how a [PDF background](pdf-backgrounds.md)'s form fields keep plain names, like
`name`, while each document says where their values come from.

## Interpolating into text with Jinja

Inside any displayed string, reference a variable with double braces. Values are rendered
with Jinja and **stringified** — you see `str(value)`.

<!-- snippet: before=@guide-variables-1 -->
```yaml
Document Variables:
  - >
    This document defines a, b, c, d, e, and f.
  - - a = {{a}}
    - b = {{b}}
    - c = {{c}}
    - d = {{d}}
    - e = {{e.key2}}      # index into a mapping
    - f = {{f}}
```

```{image} /_static/snippets/guide-variables-3.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 398px
```

Use dotted access (`{{e.key2}}`) to reach into nested mappings.

Templates work in headings, paragraphs and list items, and in every text field of a block:
`caption: "Span {{ beam.span }} m"`. See [Templates in blocks](../reference/blocks.md#block-templates).

:::{tip}
A paragraph immediately followed by a list can sometimes be misread as a bullet. A common
fix is a zero-height spacer between them:

<!-- snippet: skip a one-line fragment -->
```yaml
  - _spacer: 0    # prevents the paragraph above being read as a bullet
```
:::

(vars-passing-objects)=
## Passing Python objects into blocks — `$var`

Some blocks need **real objects**, not stringified text — for example a matplotlib figure.
For those, reference a variable with the bash-style `$name` syntax. This passes the actual
Python object through to the block's parameter.

```yaml
_vars:
  small_space: 5

Report:
  - Some text.
  - _spacer: $small_space    # reuse a consistent spacer everywhere
  - More text.
```

```{image} /_static/snippets/guide-variables-5.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 154px
```

:::{important}
`$var` is for **block parameters**, for **tables**, and for the items of a **list**
(`_ul: $members`; see [Lists from Python](#lists-from-python)). As content on its own, `$name` must
hold tabular data (a list of mappings), which renders as a table; see
[Tables from data](#tables-from-data). Any other value raises an error. For display text, use
Jinja (`{{name}}`) instead.
:::

(vars-paths)=
### Reaching inside a variable

A `$var` can go on into the value, as a `{{ }}` template does: through a mapping's keys, a
list's items, or an object's attributes. The block gets the part itself, not text.

| You write | You get |
| --- | --- |
| `$beam.span` | the attribute `span`, or else the key `span` |
| `$beam['span']` | the key `span`, or else the attribute: for a key with spaces or punctuation |
| `$loads[0]`, `$loads.0`, `$loads[-1]` | an item of a list, counted from 0; `-1` is the last |
| `$beam.supports[-1].kind` | any mix of the above |

Each step is looked up exactly as Jinja looks it up, so `$beam.span` and `{{beam.span}}`
always mean the same thing. One consequence, as in Jinja: a dot finds an attribute before a
key, so `$data.items` is a mapping's `items` method, not a key named `items`. Write
`$data['items']` for the key.

A step that isn't there is an error that says how far the path got, for example
`` Block '_spacer': $sizes has no key 'gapp'. Its keys: 'gap', 'margin'. ``

Brackets need quotes inside a flow-style mapping or list, as any YAML text with `[` does:
`_table: {data: "$rows['main']"}`. In block style, `data: $rows['main']` needs none.

(vars-computing-python)=
## Computing variables in Python — `_py`

The [`_py` block](#block-py) executes Python with the
`_vars` dictionary as its scope. Variables you create in Python become available to the
rest of the document, and vice versa.

```yaml
Report:
  - _py:
      namespace: py1
      source: |
        import math
        a = 3
        b = 4
        c = math.sin(a / b)
  - - a = {{py1.a}}
    - b = {{py1.b}}
    - c = {{py1.c}}
```

```{image} /_static/snippets/guide-variables-6.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 560px
```

This is how you construct objects that don't exist in YAML — such as a matplotlib figure —
and hand them to a block via `$var`:

```yaml
Report:
  - _py:
      echo: false
      source: |
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        ax.plot([0, 1, 2], [0, 1, 4])
  - _matplotfig:
      fig: $fig
      caption: "Figure 1: A computed plot"
```

```{image} /_static/snippets/guide-variables-7.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 532px
```

See [Namespaces](#namespaces) for what `namespace: py1` does.

:::{tip}
Data that several documents share (a design schedule, section tables, analysis results)
belongs in the project config's [`_data`](data-sources.md), where it is named once and
used by name in every document.
:::

(vars-loadjson)=
## Loading variables from JSON — `_loadjson`

The [`_loadjson` block](#block-loadjson) reads a JSON
file into your variables at render time, optionally under a namespace.

```yaml
Report:
  - _loadjson:
      path: extra_vars.json
      namespace: extra_vars
  - - bn = {{extra_vars.bn}}
    - dx = {{extra_vars.dx}}
```

```{image} /_static/snippets/guide-variables-8.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 154px
```

(vars-dumpjson)=
## Writing variables to JSON — `_dumpjson`

The [`_dumpjson` block](#block-dumpjson) writes variables defined so far in the document
to a JSON file. A dotted name writes a nested value:

<!-- snippet: skip writes a JSON file; it draws nothing -->
```yaml
Report:
  - _dumpjson:
      path: out/values.json
      vars: [beam.span, phi]   # {"beam": {"span": 6.0}, "phi": 0.9}
```

## Namespaces

`_py` and `_loadjson` accept an optional `namespace`. When you provide one, the
variables they create are nested under that name in the variable dictionary, so you access
them as `{{namespace.variable}}`. Without a namespace, the variables land at the top level
and are accessed directly as `{{variable}}`.

This keeps computed or loaded values from colliding with the variables you defined in
`_vars`.

`_dumpjson` accepts a `namespace` too, the other way round: it writes the names inside
that mapping at the top level of the file, so `_loadjson` with the same `namespace` puts
them back where they were.

## Auto-filling PDF form fields

When you overlay your document onto a [PDF background](pdf-backgrounds.md), any variable
whose name **exactly matches** a form-field name in the background PDF automatically fills
that field. A field can take its value from data through `_vars`, such as
`name: "{{ project.name }}"` (see [Values from data](#values-from-data)). See
[PDF backgrounds](pdf-backgrounds.md#auto-populated-form-fields) for details and how to avoid
accidental clashes.
