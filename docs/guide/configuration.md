# Configuration

YMPrint has **three categories** of configuration, applied across a stack of **priority levels**.
A minimal amount of configuration goes a long way because every level inherits from the one
above it.

## The three categories

| Key | Category | Controls |
| --- | --- | --- |
| `_doc` | Document template | Page size, orientation, and one or more named page templates (margins + PDF background). |
| `_style` | Text styles | Body and heading fonts, colours, size, line spacing, bullet styling; where the project's own fonts are, and the fallback for a missing one (`fonts`, see [Fonts](../reference/fonts.md)). |
| `_tablestyle` | Table styles | Cell padding, header text, row colours and rule lines. |

## The priority levels

Configuration is resolved from these sources, each overriding the previous:

1. **Internal defaults** (lowest priority) — bundled with YMPrint.
2. **Application config** — the house style of a [custom application](custom-applications.md), if you are using one. Plain `ym` has none.
3. **Project config** — a shared `*.ymprint.yml` discovered in the document's directory or a parent directory.
4. **Explicit config** — a config directory passed with `--config-dir` (or `--config-file` for `ym live`).
5. **Document config** (highest priority) — front matter written directly in the report.

Each level **inherits** from the level above it, so you only need to specify what you want
to change. Setting just the body font in your document leaves every other default intact.

```text
internal defaults  ─►  app config  ─►  project config  ─►  --config-dir  ─►  document front matter
   (lowest)                                                                   (highest, wins)
```

:::{note}
Currently the document template uses a **single content frame**. This only matters if you
want something like a two-column layout where text flows into a second column on the same
page. Everything else — page templates, margins, backgrounds — is fully configurable.
:::

## Inline (document) configuration

Put configuration keys at the **root** of your report file, above your content. This is the
highest-priority level and is the simplest way to style a one-off document.

```yaml
_style:
  body:
    font: NotoSans
  headings:
    font: AppleGaramond
    ratio: minor third
    color: "#dd9922"

Customizing your document:
  - >
    Everything below inherits the styles above.
```

```{image} /_static/snippets/guide-configuration-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 366px
```

## Project configuration

To make several documents share a look, place a config file named `*.ymprint.yml` in a
parent directory. YMPrint walks up from the document's directory and uses the nearest
one it finds. You can also point at a specific directory with `--config-dir`; it is
layered over the discovered project config, so it only needs the settings that differ.

```bash
ym convert report.yml --config-dir ../shared-config
```

A project config file holds the same `_doc`, `_style`, and `_tablestyle` keys. Any document
that doesn't override a given setting inherits it from the project config, which in turn
inherits from the internal defaults.

The project config's directory is the **project root**. The project config can also
declare the project's data files once, by name, under `_data`; see
[Project data](data-sources.md).

(cfg-doc)=
## Document template — `_doc`

Controls the page itself. Page size and orientation are document-wide; margins and PDF
backgrounds are set per **named page template**. Declare one or more templates under
`templates` — the **first one listed is the template your document starts on**.

<!-- snippet: after=@guide-configuration-4 -->
```yaml
_doc:
  page-size: a4          # a4, letter, etc., or [width, height] in points (document-wide)
  landscape: false       # document-wide
  templates:
    cover:               # first listed → the document starts here
      margins:
        top: 144.0       # points (72 pt = 1 inch)
        left: 72.0
        right: 72.0
        bottom: 72.0
      background:        # path to a PDF to overlay onto — see PDF backgrounds
        filepath: cover.pdf
        relative-to: source
    body:                # switch to this with _pagebreak / _nextpagetemplate
      margins:
        top: 72.0
        left: 72.0
        right: 72.0
        bottom: 72.0
      background: null
```

```{image} /_static/snippets/guide-configuration-2.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

| Key | Meaning |
| --- | --- |
| `page-size` | Named page size, e.g. `a4`, `letter`, or an explicit `[width, height]` in points, e.g. `[960, 540]`. Document-wide. |
| `landscape` | `true` to rotate a named page size to landscape. Ignored for an explicit `[width, height]`, which is used as written. Document-wide. |
| `slides` | `true` turns on slide mode: every top-level heading becomes one slide on its own page, so no `_pagebreak` is needed. Default `false`. |
| `templates` | Mapping of template name → page template. The first entry is the starting template. |
| `templates.<name>.margins` | Page margins in points (`top`, `left`, `right`, `bottom`). |
| `templates.<name>.background` | Path to a PDF whose pages are used as a background. See [PDF backgrounds](pdf-backgrounds.md). |

### Custom page sizes

Pass `page-size` a `[width, height]` list (in points, 72 pt = 1 inch) for any page
size or screen format:

<!-- snippet: after=sample-body.yml -->
```yaml
_doc:
  page-size: [960, 540]   # 16:9, 13.33 × 7.5 in (the PowerPoint widescreen size)
```

```{image} /_static/snippets/guide-configuration-3.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 900px
```

Because sizes are in points, `[1920, 1080]` is a 26.7 × 15 in page. PDF viewers scale
the page to fit the screen, so what matters is the size of your text *relative* to the
page: on `[960, 540]` a body size of 24–32 pt reads well on a projector.

### Switching page templates

Within your report content, switch templates with two blocks:

- `_pagebreak: <name-or-index>` — insert a page break and use the named (or 0-indexed)
  template for the following pages. Called with no value (`_pagebreak:`), it just breaks the
  page and keeps the current template.
- `_nextpagetemplate: <name-or-index>` — arm the template to switch to at the **next** page
  break, without inserting a break itself.

<!-- snippet: before=@guide-configuration-2 -->
```yaml
Report:
  - The cover page uses the "cover" template.
  - _pagebreak: body       # break, and use "body" from here on
  - Now on the body template.
  - _nextpagetemplate: 0   # arm a switch back to the first template (by index)
  - _pagebreak:            # the break applies the armed template
```

```{image} /_static/snippets/guide-configuration-4.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

(cfg-style)=
## Text styles — `_style`

Controls body and heading typography. Alongside the default `body` and `headings` families,
`_style` can define **named text styles** under `styles` — alternate families you switch
between within the document with the [`_textstyle`](#style-switching) block.

<!-- snippet: after=sample-styles.yml -->
```yaml
_style:
  headings:
    font: Helvetica
    color: "#222222"
    ratio: Major Third      # typographic scale as a musical interval
    underline: false        # underline every heading
  body:
    font: Helvetica
    color: black
    size: 10                # points
    spacing: 1.7            # line spacing ratio
    align: left             # left | center | right | justify
    bullets:
      font: DejaVuSans      # has every symbol below
      size: 10
      color: black
      symbols: "•‣⁃∘"        # bullet glyphs by nesting depth
      spacing: 10
      indent-bullet: 20
      indent-text: 40
  styles:                   # named styles (see "Named text styles" below)
    fine-print:
      body:
        size: 8
        color: "#666666"
    callout:
      body:
        size: 12
        align: center
      headings:
        ratio: major third
```

```{image} /_static/snippets/guide-configuration-5.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 450px
```

### Headings

| Key | Meaning |
| --- | --- |
| `font` | Heading font family (see [Fonts](../reference/fonts.md)). |
| `color` | Heading colour, hex or name. |
| `ratio` | Typographic scale expressed as a **musical interval** — e.g. `minor third`, `major second`, `Major Third`. Larger intervals produce a bigger jump between heading levels. |
| `align` | Text alignment — `left`, `center`, `right`, or `justify` (default `left`). |
| `underline` | `true` to underline every heading (default `false`). |

### Body

| Key | Meaning |
| --- | --- |
| `font` | Body font family. |
| `color` | Body text colour. |
| `size` | Body font size in points. |
| `spacing` | Line-spacing ratio. |
| `align` | Text alignment — `left`, `center`, `right`, or `justify` (default `left`). |
| `underline` | `true` to underline body paragraphs (default `false`). |
| `bullets` | Bullet styling — font, glyph hierarchy (`symbols`), colour, size, and indentation of the bullet (`indent-bullet`) and its text (`indent-text`). A symbol the bullet font can't draw is drawn in `DejaVuSans` instead. Numbers in `_ol` use the body font. |

:::{note}
`align` and `underline` are available on `body`, `headings`, and every named style. Both are
inherited by named styles like any other field.
:::

(style-code)=
### Code

`code` sets how [`_code`](#block-code) and [`_py`](#block-py) blocks look:

| Key | Default | Meaning |
| --- | --- | --- |
| `theme` | `light` | `light` (Paper Light, for white pages) or `dark` (Ink Dark, for dark pages and slides). |
| `size` | 0.9 × `body.size` | Code text size in points. |
| `spacing` | `1.55` | Line spacing, as a multiple of `size`. |

<!-- snippet: after=sample-code.yml -->
```yaml
_style:
  code: {size: 9}
  styles:
    dark-slide:
      body: {color: "#f3effa"}
      code: {theme: dark, size: 24}
```

```{image} /_static/snippets/guide-configuration-6.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 558px
```

Like `body` and `headings`, `code` is inherited by named styles, so after
`_textstyle: dark-slide` every code block is dark and 24 pt. A block's own `theme` and
`size` win over the style.

(style-named)=
### Named text styles

Under `styles`, declare any number of **named families**. Each name maps to a **sparse
override** of the default family — you specify only what differs, and every unspecified field
(fonts, colours, bullets, alignment …) is inherited from `body`/`headings`. This mirrors the
inherit-from-defaults behaviour of the config system itself.

<!-- snippet: after=sample-styles.yml -->
```yaml
_style:
  body:     { font: NotoSans, size: 10, color: black, spacing: 1.7 }
  headings: { font: AppleGaramond, ratio: minor third, color: "#dd9922" }
  styles:
    fine-print:               # a smaller, grey family
      body:
        size: 8
        color: "#666666"
    callout:                  # a larger, centred family with bigger headings
      body:
        size: 12
        align: center
      headings:
        ratio: major third
```

```{image} /_static/snippets/guide-configuration-7.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 471px
```

Switching to a named style swaps the **whole family** — body paragraphs, bullet lists,
the derived `h1`…`h6` headings and code blocks all follow the active style. Because heading sizes are derived
from `body.size` (`body.size × ratio`), a named style with a smaller `body.size` also shrinks
its headings.

The special name **`default`** is always available and refers to the top-level `body`/
`headings`. Switching to an undeclared name raises an error.

(style-switching)=
### Switching text styles

Within your report content, change the active family with the `_textstyle` block:

- `_textstyle: <name>` — activate the named style (or `default`) **from that point onward
  within its section**, and for every nested descendant. It renders nothing of its own.

`_textstyle` is **scoped to the list it appears in**: it restyles every following sibling in
that frame plus their descendants, and reverts automatically when the section (list) ends.
There is no need to switch back manually unless you want to change style *within* the same
section. (This differs from page templates, which persist across sections until you switch
them again.)

<!-- snippet: before=@guide-configuration-7 -->
```yaml
Legal disclaimer:
  - _textstyle: fine-print     # applies from here down in THIS section
  - This paragraph is fine-print.
  - Sub-clause:
      - Inherited fine-print (a nested descendant).
  - _textstyle: default        # switch back within the same section
  - Back to the default style.

Next section:
  - Body style again — the disclaimer's scope ended with its list.
```

```{image} /_static/snippets/guide-configuration-8.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 408px
```

:::{note}
Named styles apply to **paragraphs, headings, and bullet/numbered lists**. Other blocks
(admonitions, quotes, code, images, tables) keep their own styling regardless of the active
text style.
:::

(cfg-tablestyle)=
## Table styles — `_tablestyle`

Controls how tables (lists of mappings) are drawn.

<!-- snippet: after=sample-table.yml -->
```yaml
_tablestyle:
  cell-padding:
    top: 7.5
    left: 15
    right: 15
    bottom: 7.5
  headers:
    text:
      font: Helvetica
      size: 12
      color: "#000000"
      bold: true
    row:
      color: "#ffffff"
      lines:
        - above
        - below
  body:
    text:
      font: Helvetica
      size: 11
      color: black
    rows:
      color:
        even: "#ffffff"
        odd: "#ffffff"
      lines:
        - above
```

```{image} /_static/snippets/guide-configuration-9.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 465px
```

| Section | Meaning |
| --- | --- |
| `cell-padding` | Inner padding of every cell, in points. |
| `headers.text` | Font, size, colour, and weight of header cells. |
| `headers.row` | Header background colour and which rule `lines` to draw (`above`, `below`). |
| `body.text` | Font, size, and colour of body cells. |
| `body.rows.color` | Row banding — separate colours for `even` and `odd` rows. |
| `body.rows.styles` | Named row colours that a [`_table`](#block-table)'s `row_style` can apply, e.g. `{critical: "#ff0000"}`. Added to the built-in `danger` (`#f8d7da`) and `warning` (`#fff3cd`). |
| `body.rows.lines` | Which rule lines to draw around body rows. |
| `body.rows.padding`, `headers.row.padding` | Those rows' cell padding, in points, over `cell-padding`: a number for every side, or any of `top`, `left`, `right`, `bottom`. |

A compact table: tighter body rows, a roomier header.

<!-- snippet: after=sample-table.yml -->
```yaml
_tablestyle:
  headers:
    row:
      padding: {top: 6, bottom: 6}
  body:
    rows:
      padding: {top: 2, bottom: 2}
```

```{image} /_static/snippets/guide-configuration-10.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 465px
```

## Putting it together

A document that changes only what it needs, inheriting everything else:

```yaml
_doc:
  background: background.pdf
_vars:
  project_no: NS-2026-114
_style:
  body:
    size: 9
  headings:
    ratio: major second

Custom styling with PDF backgrounds:
  - >
    Only the background, body size, and heading ratio are overridden. Margins,
    colours, bullet styles, and table styling all come from the defaults.
```

```{image} /_static/snippets/guide-configuration-11.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 600px
```
