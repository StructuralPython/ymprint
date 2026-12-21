# Document structure

A YMPrint document is an ordinary YAML file. The **shape of the YAML is the shape of the
document**: nesting becomes hierarchy, list order becomes reading order. This page explains
how each YAML construct is rendered.

## The core idea: keys are headings

A mapping key whose value is document content becomes a **heading**, and the value is laid
out underneath it.

```yaml
Report title:
  - First paragraph under the heading.
  - Second paragraph under the heading.
```

```{image} /_static/snippets/guide-document-structure-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 256px
```

Because a YAML key can only have **one** value, anything with more than a single piece of
content underneath a heading must be written as a **list**. A list is a **sequence of
content items rendered in order**: a string becomes a paragraph, a mapping becomes a
sub-heading with its own content. A list is *not* a bulleted list — bullets and numbers are
opt-in via the [`_ul` and `_ol`](#bullet-lists) blocks.

### Heading → paragraph → sub-heading

To build a `Heading → Paragraph → Sub-heading` structure you need a list, because the
paragraph *and* the sub-heading are effectively two values under the top-level heading:

```yaml
Report title:
  - >
    A paragraph that sits directly under the top-level heading.
  - Sub-heading:
      >
      Turning a list item into a key/value pair makes the key a sub-heading and
      its value the content beneath it.
```

```{image} /_static/snippets/guide-document-structure-2.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 586px
```

### Heading → paragraph (repeated)

If you only ever have one paragraph per heading, you can skip the list and use a plain
`key: value` structure:

```yaml
Introduction: >
  A single paragraph under the "Introduction" heading.
Scope: >
  A single paragraph under the "Scope" heading.
```

```{image} /_static/snippets/guide-document-structure-3.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 342px
```

(heading-levels)=
### Heading levels

A heading's level is the number of headings above it, plus one. Lists and mappings
don't add levels, so the two spellings below give the same document: `Report` is h1,
`Scope` is h2 and `Details` is h3.

```yaml
Report:
  - Introduction text.
  - Scope:
    - Details: text
```

```{image} /_static/snippets/guide-document-structure-4.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 154px
```

```yaml
Report:
  Scope:
    Details: text
```

```{image} /_static/snippets/guide-document-structure-5.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 154px
```

Text styles define six heading levels. A heading nested more deeply renders in the
h6 style (it still has its true depth in the PDF's bookmarks).

### Bookmarks

Every heading becomes a bookmark in the PDF (in the viewer's outline or bookmarks
panel), nested the way the headings are. In slide mode, each slide is one bookmark,
named by its title.

## Paragraphs and line wrapping

Use YAML's block scalar `>` to write a word-wrapped paragraph. Single newlines in the
source are folded into spaces; a **blank line** starts a new paragraph.

```yaml
Notes:
  - >
    You can insert linebreaks wherever you want within the YAML source, but new
    paragraphs won't be created unless you use two newlines (a blank line).

    This is a second paragraph.
```

```{image} /_static/snippets/guide-document-structure-6.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 620px
```

:::{tip}
Inline markdown is supported inside text — see [Inline formatting](#inline-formatting)
below.
:::

(bullet-lists)=
## Bullet lists — `_ul`

A bare list is a sequence of paragraphs/sub-sections (see above), **not** a bulleted list.
To render bullets, wrap the items in a `_ul` block:

```yaml
Standard content types:
  _ul:
    - Bullet 1
    - Bullet 2
    - Bullet 3
```

```{image} /_static/snippets/guide-document-structure-7.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 447px
```

:::{note}
This is a change from earlier versions, where a plain list of strings was auto-bulleted.
A list on its own now means "these items in order" (paragraphs and sub-sections); bullets
are explicit. This removes the ambiguity where a single wrapped paragraph under a heading
would come out as a one-item bullet.
:::

### Nested bullets

Indent sub-bullets under the bullet they belong to. The bullet symbol changes with depth
(the default hierarchy is `•‣⁃∘`):

```yaml
_ul:
  - Bullet 1
  - Bullet 2
    - Sub-bullet A
    - Sub-bullet B
      - Sub-sub-bullet
  - Bullet 3
```

```{image} /_static/snippets/guide-document-structure-8.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 179px
```

Two other spellings give the same result: a nested list as its own item
(`- - Sub-bullet A`), or the parent bullet written as a key (`- Bullet 2:`) with the
sub-bullets beneath it. The same forms work in `_ol`.

### Empty bullets

A bare `-` is a blank bullet (or a blank numbered line in `_ol`), which is handy as a
placeholder to fill in by hand:

```yaml
_ul:
  - First
  -
  - Third
```

```{image} /_static/snippets/guide-document-structure-9.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 77px
```

(lists-from-python)=
### Lists from Python

When the items are computed, give `_ul` or `_ol` the variable that holds them, with
[`$var`](#vars-passing-objects), instead of writing them out. Nest lists for sub-items:

```yaml
Load cases:
  - _py:
      echo: false
      source: |
        cases = []
        for kind, parts in {"Gravity": ["Dead", "Live", "Snow"], "Lateral": ["Wind"]}.items():
            cases.append(kind)
            cases.append([f"{p} ({kind.lower()})" for p in parts])
  - _ul: $cases
```

```{image} /_static/snippets/guide-document-structure-lists-from-python.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 236px
```

The list is read as the YAML would be: a nested list (or tuple) is a sub-list of the item
before it, and a mapping is items with their sub-lists (`{"Gravity": ["Dead", "Live"]}`).
An empty list prints nothing. Items are shown as their text, exactly: they aren't `{{ }}`
templates or Markdown, which is what you want for data such as `a < b` or `x**2`.
A path [reaches inside](#vars-paths) a variable, as elsewhere: `_ul: $beam.notes`.

:::{note}
**Why not a `{% for %}` loop?** Jinja fills in the text of *one* item or paragraph, after
the YAML has been read, so a loop can't make several items. In `_ul`,
`- "{% for m in members %}{{m}}{% endfor %}"` is one bullet with every member run
together. In a paragraph, a loop over several lines is an error, because each line is
filled in on its own. A loop with `<br/>` between the values gives lines that look like
bullets, but they are one paragraph, with no hanging indent and no nesting. And
`{{ members[3] }}` written for each item needs the count up front: past the end, it
prints `{{ no such element ... }}` rather than stopping. `_ul: $members` has none of these
limits.
:::

## Ordered lists — `_ol`

Wrap the items in an `_ol` block. Numbering is automatic by position, and nesting a list
inside an item creates a nested numbered list:

```yaml
Ordered list:
  _ol:
    - First item
    - Second item
    - - Nested first
      - Nested second
```

```{image} /_static/snippets/guide-document-structure-10.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 240px
```

The forms of [Lists from Python](#lists-from-python) work in `_ol` too: `_ol: $steps`.

## Tables

A list of **two or more** same-shaped mappings becomes a **table**. The keys of the first
mapping are the column headers, and each mapping is a row. (A list with a single mapping is
treated as a sub-section, not a one-row table — this keeps you from accidentally creating a
table when you meant a [`_ul`](#bullet-lists) or a sub-heading.)

```yaml
Tables:
  - Item Number: 12.01
    Description: There is a problem here. This report documents it.
    Location: Under the stairs
  - Item Number: 12.02
    Description: There are five ladybugs on the table cloth.
    Location: Kitchen
  - Item Number: 45
    Description: The item numbers are arbitrary values you structure.
    Location: This table
```

```{image} /_static/snippets/guide-document-structure-11.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 696px
```

Table appearance (padding, header style, row banding, rule lines) is controlled by
`_tablestyle`. See [Configuration → Table styles](#cfg-tablestyle).

(tables-from-data)=
### Tables from data

Data computed in a `_py` block, or read from a [`_data`](data-sources.md) source, renders as
a table when you use it as content with `$name`. It must be a list of mappings: one per row,
with the keys as the column headers.

<!-- snippet: vars=beam -->
```yaml
Utilization summary:
  - _py:
      echo: false
      source: |
        rows = [{"Member": k, "DCR": v["DCR"]} for k, v in utilizations.items()]
  - $rows
```

```{image} /_static/snippets/guide-document-structure-12.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 419px
```

The cells are shown as they are (`str(value)`), not run through Jinja, so a computed value
containing `{{` is shown as written. A one-row list is still a table here.

For column selection, headers, number formats, sorting and colour-coded rows, use the
[`_table` block](#block-table).

## Inline formatting

Text values support a small amount of inline markdown, converted to styled runs in the PDF:

| Markdown | Renders as |
| --- | --- |
| `` `code` `` | inline code on a light grey background in a monospace face |
| `*emphasis*` | *italic* |
| `**strong**` | **bold** |
| `[label](url)` | a clickable link (images can be links too: [`_img` `link`](#img-link)) |

```yaml
Notes:
  - >
    There are `three` categories of configuration, and the **document config**
    always wins over *project* config.
```

```{image} /_static/snippets/guide-document-structure-13.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 607px
```

## Configuration and blocks

Two kinds of underscore-prefixed keys change the default behaviour:

- **Front-matter configuration** at the document root — `_doc`, `_style`, `_tablestyle`,
  and `_vars`. These set page layout, styling, and variables. See
  [Configuration](configuration.md) and [Variables](variables.md).
- **Blocks** anywhere in the content — `_img`, `_info`, `_code`, `_py`, `_spacer`, and
  friends. These expand into custom content. See the [Blocks reference](../reference/blocks.md).

```yaml
_style:            # front-matter configuration
  body:
    font: NotoSans

Report:
  - Photo:
    _img:          # a block
      source: photo.png
      caption: "Figure 1"
```

```{image} /_static/snippets/guide-document-structure-14.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 640px
```

## A complete example

```yaml
Report title:
  - >
    Here is the first paragraph. You will notice the `-` character creates a YAML list.
  - Sub-heading: >
      A paragraph and a sub-heading under one top-level heading require a list.
  - Standard content types:
    - Bullets:
        _ul:
          - Bullet 1
          - Bullet 2
    - Ordered list:
        _ol:
          - First item
          - Second item
    - Tables:
      - Item Number: 12.01
        Location: Under the stairs
      - Item Number: 12.02
        Location: Kitchen
```

```{image} /_static/snippets/guide-document-structure-15.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 494px
```
