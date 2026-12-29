# Blocks reference

Blocks are YMPrint's special content types for things plain YAML prose can't express —
images, admonitions, code, figures, and more. Some mirror markdown (images, code blocks);
others extend it (admonitions, styled horizontal rules, executable Python).

## Block syntax

A block is a **key that begins with an underscore**, e.g. `_img` or `_spacer`. Its value is
a block-specific data structure, typically either a scalar or a mapping that allows several arguments to be passed.

Blocks appear wherever content is allowed, typically as list items:

```yaml
Report:
  - Photos:
    _img:
      source: photo.png
      caption: "Figure 1"
  - _info: A short informational note.
  - _pagebreak:
```

```{image} /_static/snippets/reference-blocks-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 639px
```

All block codes accept an optional, user-defined **id** after a second underscore, e.g. `_hrule_red` and
`_hrule_blue` are both handled by the `_hrule` block — the id simply keeps the YAML keys
unique when you use several in one list and allows you to meaningfully identify them if you are using several in a row.

The id does not affect how the block is executed. It is simply an optional identifier.

The block code runs up to the **second** underscore. A key is only a block if that
code is registered, so `_py_setup` is a `_py` block (id `setup`), but `_pysetup` is not:
its code would be `_pysetup`. An unregistered key like that is rendered as an ordinary
heading, with a warning: it is usually a typo, so the warning suggests the nearest block
(`'_tabel' looks like a block, but there is no '_tabel' block … Did you mean '_table'?`).
`ym convert` prints it; rendering from Python raises it as a `UserWarning`.

A block's value is checked before the block runs: a missing field, a value of the wrong
type, or a key the block doesn't have (often a typo, such as `langauge:` under `_code`)
stops the render with a message that names each problem:

```text
Block '_code' has 1 problem in its value:
  - langauge: Extra inputs are not permitted
```

`_help: _code` lists the keys a block takes.

(block-templates)=
Every text field of a block may use `{{ }}` templates, as a paragraph does: a caption, a
quote and its attribution, a callout, an image's `source` and `link`, a table's `headers`,
a rule's `color`, a JSON `path`, and so on. The template is rendered once the value is
checked, so `caption: "Span {{ beam.span }} m"` reads "Span 6.0 m". The exceptions are code
(`_code` and `_py` `source`, where `{{` can be part of the code) and `_table`'s `row_style`,
which is rendered once per row. A field that takes a number or an object takes a `$var`
instead (see [Reaching inside a variable](../guide/variables.md#vars-paths)).

You can add your own blocks by building a [custom application](../guide/custom-applications.md).

## Block catalogue

| Block | Purpose |
| --- | --- |
| [`_img`](#block-img) | Embed an image with an optional caption. |
| [`_drawing`](#block-drawing) | A drawing from YmStudio's drawing editor, printed to scale; its geometry as shapely objects. |
| [`_matplotfig`](#block-matplotfig) | Embed a matplotlib figure object with an optional caption. |
| [`_info` / `_warning` / `_danger` / `_tip` / `_note`](#block-admonitions) | Callout boxes. |
| [`_blockquote`](#block-blockquote) | A quotation with attribution. |
| [`_code`](#block-code) | A non-executable code block. |
| [`_py`](#block-py) | Execute Python and optionally show the syntax-highlighted source. |
| [`_hc`](#block-hc) | Run Python and typeset it as handcalcs calculations. Needs `ymprint[hc]`. |
| [`_loadjson`](#block-loadjson) | Load variables into the document from a JSON file. |
| [`_dumpjson`](#block-dumpjson) | Write variables from the document to a JSON file. |
| [`_table`](#block-table) | A table from data, with column, format, sort and row-style options. |
| [`_p`](#block-p) | A standalone paragraph, with a selectable text style. |
| [`_ul`](#block-ul) | An unordered (bulleted) list. |
| [`_ol`](#block-ol) | An ordered (numbered) list. |
| [`_include`](#block-include) | Build a partial document in place. |
| [`_conditional`](#block-conditional) | Show content only when a condition holds, or other content when it doesn't. |
| [`_pagebreak`](#block-pagebreak) | Force a page break, optionally switching page template. |
| [`_nextpagetemplate`](#block-nextpagetemplate) | Arm the page template to switch to at the next break. |
| [`_slide` / `_frame`](#block-slide) | Choose a slide's layout and template; route content into a frame. Slide mode only. |
| [`_hrule`](#block-hrule) | A customizable horizontal rule. |
| [`_spacer`](#block-spacer) | Insert vertical whitespace. |
| [`_help`](#block-help) | Help for a block, or a look at a value, over the page while you write. |

Installed packages can add more blocks; see
[Installed blocks](api.md#plugin-blocks).

---

(block-img)=
## `_img` — Images

Embed a raster image (PNG, JPEG, …) with a caption. Paths are relative to the report file
(or absolute).

<!-- snippet: wrap -->
```yaml
_img:
  source: catpuccin.png
  caption: "Figure 1: The catpuccin cat"
  width_ratio: 0.3
```

```{image} /_static/snippets/reference-blocks-2.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 213px
```

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `source` | ✅ | — | Path to the image, relative to the `.yml` file or absolute. (`src` is accepted as a deprecated alias.) |
| `caption` | | — | Optional caption text shown below the image. Omit it for an image with no caption. |
| `width_ratio` | | `1` | Scale factor relative to the available content width. The image is automatically shrunk to fit the frame if it would overflow. (`scale_ratio` is accepted as a deprecated alias.) |
| `link` | | — | Makes the image clickable. A URL (`https:`, `mailto:`, `file:`, …) is used as it is; anything else is a file path, relative to the `.yml` file or absolute. The file doesn't have to exist when you render. |
| `namespace` | | — | Deprecated: a drawing goes in a [`_drawing`](#block-drawing) block, with its `namespace` there. |

For a drawing from YmStudio's drawing editor, use [`_drawing`](#block-drawing). (An `_img`
of a drawing still prints, as it did in 0.29.)

(img-link)=
### Linking an image to a video or web page

Give the image a `link` and clicking it in the PDF opens that page or file. In slides this
makes a video thumbnail: clicking it plays the video in your default video player.

```yaml
The BBC visits the Atlas computer:
  - _img:
      source: images/bbc_1966.png
      link: C:/Users/connor/Videos/bbc_atlas_1966.mp4   # or a path relative to the .yml
  - _img_site:
      source: images/qr.png
      link: https://structuralpython.com
```

```{image} /_static/snippets/reference-blocks-3.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 641px
```

Whether a click opens a *local file* depends on the PDF viewer. Okular opens it; Acrobat asks
first, or blocks it under strict security settings; browser PDF viewers usually don't open
local files. Web links work everywhere. Use an absolute path when the slides and the video
won't move together.

---

(block-drawing)=
## `_drawing` — Drawings to scale

A drawing from YmStudio's drawing editor: an `.svg` in the document's `_drawings/` folder.
YmStudio's `/drawing` command makes one and puts this block in.

```yaml
_drawing:
  source: _drawings/base-plate.svg
  caption: "Figure 2: Base plate"
```

```{image} /_static/snippets/reference-blocks-4.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 320px
```

- A drawing with a scale (set in the drawing editor) prints at its **true size**, so it
  measures right on paper: `width_ratio` doesn't resize it. One bigger than the page's
  content box at its scale is an error that says how big it is and what fits. (The drawing
  editor shows the page, and saves a drawing that runs past it cut to the content box.)
- It is drawn as vector graphics. Its text is in the drawing's font, Liberation Sans;
  where that isn't installed, it is drawn in Helvetica, which has the same widths.
- **Over a PDF page.** A drawing can be made over a page of a PDF, such as an architect's
  sheet, in the drawing editor (Page › Draw over a PDF…). The page prints under the
  drawing, cropped to the view chosen in the editor, as vector graphics: the PDF's own
  lines, not a picture of them. The drawing names the PDF (relative to the drawing's
  folder), the page and the view; the PDF is watched like any file a document reads, and
  a missing one is an error that names it. It prints at the sheet's size when it fits the
  content box, and smaller when it doesn't, as its scale is the sheet's. The picture of
  the sheet the editor saves with the drawing (for YmStudio's card) isn't printed.

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `source` | ✅ | — | Path to the drawing (`.svg`), relative to the `.yml` file or absolute. Anything else is an error: for a picture, use `_img`. |
| `caption` | | — | Text below the drawing. |
| `width_ratio` | | `1` | For a drawing without a scale: fraction of the content width, shrunk to fit. |
| `namespace` | | — | Puts the drawing's shapes under this name as a list of `Drawing` objects (shapely geometry and style), for the blocks after it. See [Drawing geometry](#drawing-namespace). Needs `ymprint[drawings]`. |
| `export` | | — | A file name (`.pdf`): `ym build` writes the drawing there, in the build folder, as a page of PDF annotations. See [Drawing as PDF markup](#drawing-export). |

(drawing-namespace)=
(img-namespace)=
### Drawing geometry

A drawing saved by YmStudio's drawing editor carries its geometry. Give its `_drawing` a
`namespace` and the blocks after it get a list of `Drawing` objects, one for each shape drawn,
in the order they were drawn. Each has its [shapely](https://shapely.readthedocs.io) geometry
in `.geometry` and says how it's drawn, so a shape's colour, linetype or label can say what it is:

<!-- snippet: wrap -->
```yaml
- _drawing:
    source: _drawings/base-plate.svg
    namespace: plate
- _py:
    source: |
      from shapely.ops import unary_union
      outline = unary_union([d.geometry for d in plate if d.geometry.geom_type == "Polygon"])
      area = outline.area
      bolts = [d for d in plate if d.object_type == "ellipse"]
      edges = [d.geometry for d in plate if d.object_type == "linestring"]
      b1 = next(d for d in plate if d.properties.get("mark") == "B1")
      red = [d for d in plate if d.line_color == (0.8784, 0.1922, 0.1922)]
```

```{image} /_static/snippets/reference-blocks-5.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 485px
```

`Drawing` is modelled on papermodels' `Annotation`:

| Attribute | Meaning |
| --- | --- |
| `object_type` | What was drawn. It says which geometry it has: `"rectangle"`, `"diamond"`, `"ellipse"` and `"polygon"` (a closed line or freehand loop) are `Polygon`s; `"linestring"` (a line segment or polyline) and `"freedraw"` (open freehand) are `LineString`s. |
| `geometry` | The shapely geometry. |
| `text` | The shape's label (text placed in it), or `""`. |
| `line_color` | RGB, each component from 0 to 1. |
| `fill_color` | RGB, each component from 0 to 1, or `None` for no fill. |
| `fill_style` | `"solid"`, `"hachure"`, `"cross-hatch"` or `"zigzag"`. |
| `line_type` | The linetype's name (`"hidden"`, `"center"`, `"dot"`…), or `None` for a continuous line. |
| `line_weight` | Lineweight in millimetres on paper. |
| `line_opacity`, `fill_opacity` | From 0 to 1. |
| `properties` | Named values typed for the shape in the drawing editor's **Properties**, one a line as `key: value`: `mark: B1` gives `{"mark": "B1"}`. Values are text, as typed; a line without a colon is a tag with the value `""`. `{}` if none. |
| `local_id` | The shape's index in the list. |
| `element_id` | The shape's id in the drawing. |

- `ymprint.drawing_geometry.POLYGON_TYPES` and `LINESTRING_TYPES` hold the two sets of
  `object_type`s.
- Two `Drawing`s are equal when their geometry and style match; `properties`, `local_id` and
  `element_id` aren't compared.
- Text, arrows, dimensions, leaders and callouts are left out.
- Lengths are the drawing's world lengths in its unit (a feet-and-inches drawing is in
  inches), x across and y up, with the origin at the lower left of the geometry.
- Curves are discretized: circles and ellipses as `Point.buffer(1, quad_segs=16)` scaled
  and turned with `shapely.affinity`; rounded corners and curved lines as arcs sampled with
  `numpy.linspace`, 16 segments a quarter turn.
- A drawing saved before this feature has no geometry: open it in the drawing editor and
  save it again. One saved before ymdraw 0.3 has geometry but no style (`line_color` and
  the rest are `None`) until it's saved again.

(drawing-export)=
### Drawing as PDF markup

Give a `_drawing` an `export` file name and `ym build` also writes the drawing as a
one-page PDF in the build folder, with everything drawn on it as PDF annotations: markup
that can be opened, checked, moved and added to in a PDF markup tool (Bluebeam Revu,
Adobe Acrobat and the like).

<!-- snippet: skip the export is a separate PDF in the build folder -->
```yaml
Plan:
  - _drawing:
      source: _drawings/level-2.svg
      export: level-2-markup.pdf
```

- **The page.** A drawing made over a PDF page has that page, whole, under its markup,
  rotated as the sheet is. Otherwise the page is blank: the drawing's page (A4, Letter…)
  when it has one, with the drawing where the page puts it, or else the drawing's own size.
- **What becomes what.**

  | Drawn | Annotation |
  | --- | --- |
  | Line, polyline | Line, PolyLine; an arrow's heads are its line endings |
  | Closed line, diamond | Polygon |
  | Rectangle, ellipse | Square, Circle (a turned one is a Polygon) |
  | Freehand | Ink |
  | Text | FreeText, without a border |
  | Leader, callout, tag | FreeText with a callout line and an open arrow at its tip; the callout's box or tag's circle is drawn round the text |
  | Dimension | one Line annotation, a line dimension: its extension lines, a tick at each end, and the value as its caption |

  Pictures are left out.
- **Dimensions** use the PDF's own line dimension, composed as a markup tool's drawn
  dimension (Bluebeam Revu's Dimension tool), so a tool knows them as dimensions and can
  edit them: the line joins where the extension lines start (`/L`), the dimension line is
  drawn across from it (`/LL`), the extension lines run on past it (`/LLE`), each end has
  a tick (`/LE /Slash`), and the value is its caption, centred in a break in the line
  (`/Cap`, with its font and colour in `/DS` and `/RC`), as the drawing editor draws it;
  beside a line too short for that, it stays where the drawing has it (`/CP /Top`, `/CO`). It has no scale (`/Measure`):
  the value is the drawing's, as written. A linear dimension between points at different
  heights has its line through the nearer one, so the other extension line starts short
  of what it measures if a tool redraws it.
- **How it looks.** Each annotation looks as the drawing prints: its colours, fill,
  lineweight, linetype and opacity, square line ends, open arrowheads (the line and two barbs, 30° apart, never filled) and dimension ticks. Lineweights and
  linetypes are paper sizes, so over a PDF sheet they scale with the sheet, as on the
  drawing. Text is in Helvetica. A markup tool that redraws an annotation when it's edited
  draws it in its own style.
- Each annotation has the drawing's element id as its name (`/NM`), `ymdraw` as its author,
  and what it was drawn as (`line`, `callout`, `dimension`…) as its subject.
- **Only in `ym build`.** `ym convert` and live previews skip `export`. The PDF is one of
  the build's outputs: deleting it makes the next build write it again. `export` must be a
  `.pdf` file name in the build folder (it can be in a subfolder: `markup/level-2.pdf`).
- A drawing saved before ymdraw 0.7 can't be exported: open it in the drawing editor and
  save it again.

---

(block-matplotfig)=
## `_matplotfig` — Matplotlib figures

Embed a **matplotlib `Figure` object** that you built in a [`_py` block](#block-py).
Pass the figure through the [`$var` syntax](#vars-passing-objects).

```yaml
Report:
  - _py:
      echo: false
      source: |
        from matplotlib.figure import Figure
        fig = Figure()
        ax = fig.subplots()
        ax.plot([0, 1, 2], [0, 1, 4])
  - _matplotfig:
      fig: $fig
      caption: "Figure 1: A computed plot"
      scale_ratio: 0.8
```

```{image} /_static/snippets/reference-blocks-7.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 530px
```

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `fig` | ✅ | — | A matplotlib `Figure`, passed as `$var`. |
| `caption` | | `""` | Caption text shown below the figure. |
| `scale_ratio` | | `0.8` | Scale factor relative to the available content width. The figure is automatically shrunk to fit the frame if it would overflow.|
| `raster` | | `false` | Print the figure as a PNG at the figure's dpi instead of as vector graphics. |

The figure prints as **vector graphics**: it stays sharp at any zoom, and its text is
drawn as outlines, so it looks the same whatever fonts are installed. Two kinds of
figure print as an image instead, with a warning that says why:

- one that uses **hatching** (`hatch="//"`), which can't be drawn as vector graphics here;
- one with more than **50,000 markers** (a large scatter plot). Draw the heavy
  artists with `rasterized=True` (`ax.scatter(x, y, rasterized=True)`) to keep the
  axes and text vector, or set `raster: true`.

`raster: true` prints any figure as an image, without the warning.

:::{note}
`matplotlib` is an optional dependency — install it in the same environment as YMPrint to
use this block.
:::

---

(block-admonitions)=
## Admonitions

Callout boxes for drawing attention. Five variants are available, each taking the callout
text as its value:

```yaml
Report:
  - _info: Here is an "info" admonition.
  - _warning: Here is a "warning" admonition.
  - _danger: Here is a danger admonition.
  - _tip: Here is a helpful tip.
  - _note: This is useful when you want to give a note.
```

```{image} /_static/snippets/reference-blocks-8.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 570px
```

| Block | Use for |
| --- | --- |
| `_info` | General information. |
| `_warning` | Something the reader should be careful about. |
| `_danger` | A serious caution. |
| `_tip` | A helpful suggestion. |
| `_note` | An aside worth remembering. |

Admonition text and padding scale with the document's body size: they are designed for a
10 pt body, so with a 40 pt body (a 1080p slide) they are drawn four times as large. Block
quotes and image captions scale the same way.

---

(block-blockquote)=
## `_blockquote` — Block quotes

A quotation with an attribution line.

```yaml
_blockquote:
  quote: “What you do makes a difference, and you have to decide what kind of difference you want to make.”
  attribution: Jane Goodall
```

```{image} /_static/snippets/reference-blocks-9.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 517px
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `quote` | ✅ | The quotation text. |
| `attribution` | | Who said it. |

---

(block-code)=
## `_code` — Preformatted code

A **non-executable**, code block for pre-formatted text. Use this to display code or config
verbatim.

```yaml
_code:
  source: |
    yaml_data: is being shown
    you can put: any yaml data together
    more examples:
      - - cell-padding
        - cell_size
```

```{image} /_static/snippets/reference-blocks-10.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 485px
```

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `source` | ✅ | — | The literal text to display. Use a YAML block scalar (`|`) to preserve line breaks. A line too long for the column wraps onto the next row, indented under it; it keeps one line number. |
| `line_numbers` | | — | Show line numbers alongside the rendered source. |
| `caption` | | — | Caption shown with the rendered code. |
| `width_ratio` | | `0.75` | Width of the rendered code block relative to the content width. |
| `theme` | | from the text style | `light` (for white pages) or `dark` (for dark pages and slides). |
| `size` | | from the text style | Text size in points. |

The theme and size default to the active text style's [`code` settings](#style-code), so
a dark text style can make every code block in it dark.

To **run** code instead of just showing it, use [`_py`](#block-py).

---

(block-py)=
## `_py` — Executable Python

Execute Python with `exec()`. The document's variable dictionary is the global scope, so
any `_vars` you defined are available to the code, and any variables the code creates become
available to the rest of the document (and to blocks via `$var`).

```yaml
_py:
  echo: true
  line_numbers: true
  namespace: py1
  caption: >
    Once this executes, the variables are accessible under the py1 namespace.
  source: |
    import math
    a = 3
    b = 4
    c = math.sin(a / b)
```

```{image} /_static/snippets/reference-blocks-11.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 485px
```

:::{note}
The `|` after `source:` tells the YAML parser that this is preformatted text, to respect the line breaks exactly as written, and that text should not be wrapped. 

This is in contrast to the `>` character, often used when writing paragraph content, which allows you to break lines wherever you want in the YAML without breaking lines in the finished document.

Both the `|` and `>` character are part of the YAML spec.
:::

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `source` | ✅ | — | Python source to execute. |
| `echo` | | `true` | Whether to render the source as a highlighted code block (long lines wrap, as in `_code`). Set `false` to run silently. |
| `line_numbers` | | — | Show line numbers alongside the rendered source. |
| `caption` | | — | Caption shown with the rendered code. |
| `namespace` | | — | Nest the created variables under this name (access as `{{namespace.var}}`). Without it, variables land at the top level. |
| `width_ratio` | | `0.75` | Width of the rendered code block relative to the content width. |
| `theme` | | from the text style | `light` or `dark`, as for [`_code`](#block-code). |
| `size` | | from the text style | Text size in points, as for `_code`. |

**Output in YmStudio.** YmStudio shows what a `_py` block printed in an output area
under the block, like a Jupyter cell's output, along with the value of a bare
expression on its last line (end the line with `;` to hide it) and anything passed
to `ym.display(value)`. Values use Jupyter's display methods (`_repr_html_`,
`_repr_svg_`, `_repr_png_`, ...); a matplotlib `Figure` shows as the SVG that
`_matplotfig` prints. Only static output is shown: no LaTeX, and no HTML that needs
JavaScript. None of it reaches the PDF, and `ym build` and `ym convert` print as before.

:::{warning}
`_py` runs `exec()` in the **same** Python environment as YMPrint. External subprocess
isolation is not currently implemented. Only run documents you trust.

YMPrint is **not** intended to be operated as a public-facing web app.
:::

After execution the variables are usable everywhere:

<!-- snippet: wrap before=@reference-blocks-11 -->
```yaml
  - - a = {{py1.a}}
    - b = {{py1.b}}
    - c = {{py1.c}}
```

```{image} /_static/snippets/reference-blocks-12.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 559px
```

See [Variables → Computing variables in Python](#vars-computing-python).

---

(block-hc)=
## `_hc` — Handcalcs calculations

Run Python and typeset it with [handcalcs](https://github.com/connorferster/handcalcs):
each line shows the symbolic expression, the values substituted in, and the result.
`_hc` is available when [ym-handcalcs](../installation.md#handcalcs-optional) is
installed (`pip install "ymprint[hc]"`).

```yaml
_vars:
  w_DL: 2.5
  w_LL: 4.0

Beam design:
  - _hc: |
      ## Factored load
      L = 6.0  # span, m
      w_f = 1.25 * w_DL + 1.5 * w_LL
      M_f = w_f * L**2 / 8
  - The factored moment is {{ M_f }} kN·m.
```

```{image} /_static/snippets/reference-blocks-13.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

Like `_py`, the source runs in the document's variables: it can use `_vars` and the
results of earlier blocks, and anything it creates is available to the rest of the
document. As in handcalcs, `## ...` comments are headings, `# ...` comments are prose,
inline comments annotate their line, and `# hc:` commands work as usual.

The value is the source itself, as above, or a mapping:

<!-- snippet: wrap vars=beam -->
```yaml
_hc_moment:
  source: |
    M_f = w_f * L**2 / 8
  theme_color: "#7A1F1F"
```

```{image} /_static/snippets/reference-blocks-14.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 262px
```

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `source` | ✅ or `path` | — | Python source to run and render. |
| `path` | ✅ or `source` | — | Read the source from a `.py` file instead: the name of a [`_data`](../guide/data-sources.md) source, or an absolute path. |
| `theme_color` | | `"#0B5F66"` | A dark `#RRGGBB` colour; the calculation's whole palette is derived from it. |
| `base_size` | | the body text size | Font size, in points, that every calculation style scales from. |
| `namespace` | | — | Put the results in `_vars[namespace]` (read as `{{ namespace.var }}`, or `namespace["var"]` in Python) instead of the top level. |
| `headings` | | `document` | How `## ...` heading comments render: `document`, `calc` or `flat`. See below. Needs ym-handcalcs 0.4.0. |
| `fractions` | | `stacked` | `stacked` draws a division as a fraction, its numerator over its denominator; `inline` writes `a / b`. A division in an exponent is always inline, and a line too wide for stacked fractions writes them inline. Needs ym-handcalcs 0.6.0. |

With `path`, the calculation lives in its own `.py` file. Declare the file once in the
project's `_data`, then use its name:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
# project.ymprint.yml
_data:
  beam_calc: calcs/beam_moment.py
```

<!-- snippet: wrap -->
```yaml
- _hc:
    path: beam_calc
    namespace: beam
```

```{image} /_static/snippets/reference-blocks-16.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

A relative `path` is an error: declare the file in `_data` so documents contain no paths.
`ym live` re-renders when the file changes, and `ym build` counts it as an input of the
document. Needs ym-handcalcs 0.3.0 or later.

### Calc headings

Heading comments in a calc (`##`, `###`, `####`) are headings of the document:

- **`document`** (the default): `##` gets the level a YAML heading written at the block's
  position would get, and `###` and `####` the next two. They use the document's heading
  styles (up to h6) and appear in the PDF's [bookmarks](#heading-levels), so the same
  calculation fits at any depth, including inside a [partial](../guide/partials.md).
- **`calc`**: the calc's own heading sizes and accent colour. They're still bookmarked,
  under the heading that holds the block.
- **`flat`**: bold labels, with no heading level and no bookmark.

```yaml
Calculations:          # h1
  - Beam B01:          # h2
    - _hc:
        path: beam_calc   # `## Moment check` is h3, `### Factored moment` is h4
```

```{image} /_static/snippets/reference-blocks-17.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

In every mode, the calc follows the active [text style](#block-textstyle): its base size
is that style's body size, `# ...` prose comments use its body font and headings use its
heading font. Math stays in DejaVuSans, which has the Greek letters and operators that a
document font such as Helvetica lacks.

:::{warning}
Like `_py`, `_hc` runs its source in the same Python environment as YMPrint. Only render
documents you trust.
:::

---

(block-loadjson)=
## `_loadjson` — Load JSON variables

Read a JSON file into your variable context at render time, optionally under a namespace.

:::{tip}
For data that several documents use, declare it once in the project config with
[`_data`](../guide/data-sources.md) instead; documents then use it by name, with no path.
:::

<!-- snippet: wrap after=@reference-blocks-16 -->
```yaml
_loadjson:
  path: extra_vars.json
  namespace: extra_vars
```

```{image} /_static/snippets/reference-blocks-18.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `path` | ✅ | Path to the JSON file, relative to the report file. |
| `namespace` | | Nest the loaded values under this name (access as `{{namespace.key}}`). Without it, they load at the top level. |

<!-- snippet: wrap before=@reference-blocks-18 -->
```yaml
  - - bn = {{extra_vars.bn}}
    - dx = {{extra_vars.dx}}
```

```{image} /_static/snippets/reference-blocks-19.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 102px
```

---

(block-dumpjson)=
## `_dumpjson` — Write JSON variables

Write variables to a JSON file at render time: the counterpart of `_loadjson`. Any variable
defined at the block's position can be written: from `_vars`, or made by an earlier `_py`,
`_hc` or `_loadjson` block.

:::{tip}
For values that other documents in the project use, declare them with
[`_export`](../guide/document-exports.md) instead; YMPrint then writes them and orders the
build for you.
:::

<!-- snippet: skip writes JSON files; it draws nothing -->
```yaml
_vars:
  beam: {span: 6.0, load: 12}
  phi: 0.9

Report:
  - _dumpjson:
      path: out/values.json
      vars: [beam.span, phi]       # {"beam": {"span": 6.0}, "phi": 0.9}
  - _dumpjson:
      path: out/beam.json
      namespace: beam
      vars: [span, load]           # {"span": 6.0, "load": 12}
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `path` | ✅ | Path to the JSON file, relative to the report file (or absolute). May use `{{ }}`, e.g. one file per [parameter set](../guide/parameterized-documents.md). |
| `vars` | ✅ | The variables to write. A dotted name (`beam.span`) is looked up in, and written as, nested mappings. |
| `namespace` | | Look the names up inside this mapping and write them at the top level, so `_loadjson` with the same `namespace` reads them back. |

The file is replaced whole on each render, and left untouched when its content would not
change. Values are written as [`_export` writes them](../guide/document-exports.md#serialization):
a value with no JSON form (and no registered serializer) is an error.

---

(block-table)=
## `_table` — Tables from data

Render tabular data (a list of mappings, or a DataFrame from any library) with presentation options. For a plain table of
computed data, `- $rows` is enough; see [Tables from data](#tables-from-data).

<!-- snippet: wrap vars=rows -->
```yaml
- _table:
    data: $rows                 # or the name of a _data source: utilizations
    columns: [Member, Check, DCR]
    headers: {DCR: "D/C"}
    format: {DCR: "{:.2f}"}
    sort: [-DCR]
    row_style: "{{ 'danger' if row.DCR > 1.0 else ('warning' if row.DCR > 0.9 else '') }}"
    caption: "Table 1: Member utilizations"
```

```{image} /_static/snippets/reference-blocks-21.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 297px
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `data` | ✅ | The rows: a `$var`, a variable or data source name, or a literal list of mappings. A variable may hold a DataFrame: its columns are the table's, and a pandas index that carries information (named, or not 0, 1, 2…) comes first. See [DataFrames](#table-dataframes). |
| `columns` | | The columns to show, in order. Default: every key, in order of first appearance. |
| `headers` | | Header text per column. Default: the column name. |
| `format` | | A Python format string per column, e.g. `"{:.2f}"`. Default: `str(value)`. |
| `sort` | | Columns to sort the rows by, in priority order; prefix `-` for descending. |
| `row_style` | | A Jinja template, with `row` the row's mapping, that gives each row a row style name (or nothing). Row styles are defined under [`_tablestyle.body.rows.styles`](#cfg-tablestyle); `danger` and `warning` are built in. |
| `caption` | | Text shown below the table. |

Cells are values, not Jinja templates. Format strings work on anything that supports
Python's format specs, including units-aware quantities.

(table-dataframes)=
### DataFrames

`data` (or a `$var` used as content) can be a DataFrame from any of these, with none of
them needed otherwise:

| Library | Read as |
| --- | --- |
| pandas, Modin | rows from `to_dict("records")`; an index that carries information becomes the first column |
| polars | `DataFrame` rows; a `LazyFrame` is collected first |
| pyarrow | a `Table` or `RecordBatch` |
| narwhals | the frame it wraps |
| Dask | computed first |
| cuDF, and others with `to_pandas()` | as pandas |
| DuckDB | a relation (`duckdb.sql(...)`): its columns and rows |
| any other | through the Arrow PyCapsule stream (`__arrow_c_stream__`) or the DataFrame interchange protocol (`__dataframe__`), with pyarrow installed |

A frame that offers only those protocols, where pyarrow isn't installed, is an error that
says to install it.

---

(block-p)=
## `_p` — Standalone paragraphs

Emit a paragraph on its own, without first introducing a heading key. This is handy
for body text that follows another block — a note after an admonition, a caption-like
line under a figure — where you don't want a heading and a bare list item wouldn't let
you choose the text style.

The quickest form takes the text directly:

```yaml
Report:
  - _info: Something worth noting.
  - _p: A follow-up paragraph, no heading required.
```

```{image} /_static/snippets/reference-blocks-22.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 574px
```

Use the mapping form to pick a **text style** — any family defined in
[`_style.styles`](../guide/configuration.md#named-text-styles):

<!-- snippet: vars=figure before=@guide-configuration-7 -->
```yaml
Report:
  - _matplotfig:
      fig: $fig
      caption: "Figure 1"
  - _p:
      content: Figures are approximate; see the appendix for exact values.
      style: fine-print
```

```{image} /_static/snippets/reference-blocks-23.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 569px
```

| Parameter | Required | Default | Meaning |
| --- | --- | --- | --- |
| `content` | ✅ | — | The paragraph text. `text` is accepted as an alias. |
| `style` | | `default` | Name of the text style family to render the paragraph in. |

Paragraph text supports the same inline markdown and `{{variable}}` interpolation as
ordinary body text. An unknown `style` raises an error listing the available styles.

---

(block-ul)=
## `_ul` — Unordered lists

A bulleted list. A bare YAML list is a sequence of paragraphs/sub-sections, so bullets are
written explicitly with `_ul`. Nest a list inside an item to indent (the bullet glyph
changes with depth, default hierarchy `•‣⁃∘`).

```yaml
Findings:
  _ul:
    - The handrail is loose on the north stair.
    - Two ceiling tiles are water-stained in the lobby.
    - - a nested sub-point
      - another sub-point
```

```{image} /_static/snippets/reference-blocks-24.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 344px
```

`_ul` works as the value of a heading key (as above) or as a list item
(`- _ul: [...]`). Bullet glyph, colour, and indentation come from `_style.body.bullets`
(see [Configuration → Text styles](#cfg-style)).

**A list computed in Python.** Give `_ul` (or `_ol`) a [`$var`](#vars-passing-objects)
instead of the items:

```yaml
Members:
  - _py:
      echo: false
      source: |
        members = [f"W310x{m}" for m in (39, 45, 52)]
        loads = {"Gravity": ["Dead 1.2 kPa", "Live 2.4 kPa"], "Lateral": ["Wind 0.5 kPa"]}
  - _ul: $members
  - _ol: $loads
```

```{image} /_static/snippets/reference-blocks-25.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 197px
```

The value is read as the YAML items are: a list inside the list is a sub-list of the item
before it, and a mapping is items with their sub-lists. Tuples, ranges and other sequences
work as lists. Each item is shown as its text, as it is: not as a `{{ }}` template or
Markdown, so `a < b`, `R&D` and `x**2` print as written. Format numbers in Python
(`f"{m:.2f}"`). A value that isn't a list is an error. See
[Lists from Python](#lists-from-python).

---

(block-include)=
## `_include` — Partial documents

Builds a partial document (a YAML content file kept anywhere) where the `_include` is,
at the current heading level and text style.

<!-- snippet: before=include-b01.yml -->
```yaml
Beam B01:
  - _include:
      path: beam_check      # a `_data` name, or an absolute path
      namespace: b1         # optional: run in its own scope
      vars: $b01            # optional: a mapping to take parameters from
      with: {span: 6.0}     # optional: parameters
```

```{image} /_static/snippets/reference-blocks-26.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 636px
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `path` | ✅ | The partial's `_data` name, or an absolute path. |
| `with` | | Parameters, over `vars` and the partial's `_vars` defaults. |
| `vars` | | A mapping (usually a `$var`) to take parameters from: the names the partial declares in `_vars`, over its defaults. Other keys are ignored. See [Parameters from a mapping](../guide/partials.md#partial-vars). |
| `namespace` | | Run in a copy of the variables; afterwards, what the partial set is in `_vars[namespace]`. |

`_include: beam_check` is short for `_include: {path: beam_check}`. A partial with
front matter (`_data`, `_vars`) and no heading of its own puts its content under
`_content`. See [Partial documents](../guide/partials.md) for writing partials, scope
and paths.

---

(block-conditional)=
## `_conditional` — Content on a condition

Shows `content` when `condition` holds and `else` when it doesn't. A branch holds
anything a heading can: text, headings, lists, any block (`_py`, `_hc`, `_table`,
`_include`, a plugin's block...) and other `_conditional`s, as a list or a mapping.
It is built where the `_conditional` is, at the current heading level and text style.

```yaml
_vars: {span: 7.5, kind: beam}
Beam B01:
  - _conditional:
      condition: span > 6 and kind in ["beam", "girder"]
      content:
        - "Long span: deflection governs. Check L/360."
      else: Short span. No deflection check is needed.
```

```{image} /_static/snippets/reference-blocks-27.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 294px
```

| Parameter | Required | Meaning |
| --- | --- | --- |
| `condition` | ✅ | An expression over the document's variables, or `true`/`false`. |
| `content` | ✅ | What to show when the condition holds. |
| `else` | | What to show when it doesn't. Default: nothing. |

The condition names variables as a `_py` block does, without `$`: `_vars`, `_data`
sources and the results of blocks above it. It may use:

- `and`, `or`, `not`, `in`, `not in`, `is`, `is not`, and the comparisons `==`, `!=`, `<`, `<=`, `>` and `>=` (chained too: `3 < span <= 8`);
- arithmetic: `+`, `-`, `*`, `/`, `//`, `%` and `**`;
- attributes and indexing: `beam.span`, `loads["floor"]`, `loads.floor.D`, `members[0]`;
- numbers, strings, `True`, `False`, `None`, and lists, tuples and sets;
- unit literals, a number, a space and units: `span > 6 m`, `w <= 2.4 kPa`, `M < 50 kN*m`.
  They are read with [forallpeople](https://github.com/connorferster/forallpeople) in its
  active environment, so they need it installed. `in` after a number is always the
  operator (`10 in sizes`); write inches as `inch`.

Nothing else is evaluated. Function and method calls (`len(members)`), comprehensions,
`x if c else y`, and names or attributes starting with an underscore are errors, as
is a name that isn't defined. Compute such a value in a `_py` block above the
`_conditional`. Only the chosen branch is built, so a `_py` block in the other branch
doesn't run. `_conditional_<id>` keeps keys unique in a mapping. To choose between
more than two branches, put another `_conditional` in `else`.

---

(block-ol)=
## `_ol` — Ordered lists

A numbered list. Numbering is automatic by position; nesting a list inside an item creates
a nested numbered list.

```yaml
Recommended actions:
  _ol:
    - Re-secure the handrail.
    - Replace the stained ceiling tiles.
    - - Nested step one
      - Nested step two
```

```{image} /_static/snippets/reference-blocks-28.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 443px
```

`_ol: $var` numbers a list computed in Python, each level from 1; see [`_ul`](#block-ul).

---

(block-pagebreak)=
## `_pagebreak` — Page breaks

Force a page break. Called with no value, it just breaks the page and keeps the current
[page template](#cfg-doc). Pass the **name or 0-based index** of a page
template to switch to it for the pages that follow.

<!-- snippet: before=@guide-configuration-2 -->
```yaml
Report:
  - >
    This content ends the page.
  - _pagebreak:            # break, keep the current template
  - >
    This content starts a new page.
  - _pagebreak: body       # break AND switch to the "body" template
  - _pagebreak: 1          # equivalently, by index
```

```{image} /_static/snippets/reference-blocks-29.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

---

(block-nextpagetemplate)=
## `_nextpagetemplate` — Switch template at the next break

Arm the [page template](#cfg-doc) to switch to at the **next** page break,
without inserting a break itself. Useful when the break is produced elsewhere (for example,
by content overflowing the page). Takes the template **name or 0-based index**.

<!-- snippet: before=@guide-configuration-2 -->
```yaml
Report:
  - _nextpagetemplate: body   # the next page break will switch to "body"
  - >
    Long content that flows onto a second page, which will use the "body" template.
```

```{image} /_static/snippets/reference-blocks-30.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

---

(block-textstyle)=
## `_textstyle` — Switch text style

Activate a [named text style](#style-named) for the rest of the section it
appears in, and for every nested descendant. Takes a style **name** (declared under
`_style.styles`) or the special name `default`. It renders nothing of its own.

The switch is **scoped to its list**: it restyles every following sibling plus their
descendants, then reverts automatically when the section ends — no manual switch-back is
needed unless you want to change style again within the same section. Switching swaps the
whole family, so body paragraphs, bullet lists, and derived headings all follow the active
style. An undeclared style name raises an error.

If a `_textstyle` switch is the **first** content item under a heading, that heading adopts
the switched style too — so writing it at the top of a section restyles the whole section,
title included.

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

```{image} /_static/snippets/reference-blocks-31.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 408px
```

See [Switching text styles](#style-switching) for the full behaviour.

---

(block-slide)=
## `_slide` / `_frame` — Slide layout

Only in [slide mode](#slides) (`_doc: slides: true`). `_slide` must be the first item of a
slide and takes a layout name or a mapping of `layout` and `template`. `_frame` sends the
content that follows into the named frame of the slide's layout, until the next `_frame`.
It can be written anywhere in the slide's content, also inside a sub-section.

<!-- snippet: before=slides-front.yml -->
```yaml
Here is what people were doing in 1966:
  - _slide: two-column
  - Text in the left column
  - _frame: right
  - _img:
      source: bbc_1966.png
```

```{image} /_static/snippets/reference-blocks-32.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 640px
```

See [Slide presentations](#slides) for layouts, frames and overflow.

---

(block-hrule)=
## `_hrule` — Horizontal rules

Unlike a markdown rule, `_hrule` is configurable — width, thickness, colour, and line cap.
Use ids (`_hrule_red`, `_hrule_blue`) to keep multiple rules unique in one list.

<!-- snippet: wrap -->
```yaml
- _hrule_default: null
- _hrule_red:
    width_ratio: 0.8
    thickness: 2
    color: "#bb3322"
- _hrule_blue:
    width_ratio: 0.6
    thickness: 3
    color: "#4422dd"
    cap: round
```

```{image} /_static/snippets/reference-blocks-33.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 635px
```

| Parameter | Default | Meaning |
| --- | --- | --- |
| `width_ratio` | `1.0` | Rule width as a fraction of the content width. |
| `thickness` | `1` | Line thickness in points. |
| `color` | `#111111` | Rule colour. |
| `cap` | `square` | Line-cap style: `square` or `round`. |

Passing `null` (as with `_hrule_default: null`) draws a rule with all defaults.

---

(block-spacer)=
## `_spacer` — Vertical space

Insert an arbitrary amount of vertical whitespace, measured in points, to nudge content
positioning by hand.

```yaml
Report:
  - _spacer: 5
  - There is a 5 pt spacer above.
  - _spacer: 20
  - There is a 20 pt spacer above.
```

```{image} /_static/snippets/reference-blocks-34.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 211px
```

The value is the height of the space in points. 

:::{tip}
A `_spacer: 0` is a handy trick to stop a
paragraph being misinterpreted as a bullet when it's immediately followed by a list.
:::

---

(block-help)=
## `_help` — Help while you write

Shows help over the page while you write a document in [`ym live`](cli.md#ym-live), in a
dark panel styled like a [Rich](https://rich.readthedocs.io) panel in a terminal. Put it anywhere content goes:

<!-- snippet: skip pictures of the _help panel follow below -->
```yaml
Beam B1:
  - _help:            # every block and document key, one line each
  - _help: _table     # one block or key: what it does, its keys and an example
  - _help: $beam      # a value: its type, its size and its contents
```

| Value | Shows |
| --- | --- |
| nothing, or `blocks` | Every block (built in, from your application and from installed packages) and document key (`_vars`, `_data`, `_ul`, ...), with a line about each. |
| a block or key name | Its help: what it does, the keys it takes and an example. A block from a [custom application](../guide/custom-applications.md) shows its function's docstring. A misspelt name suggests the closest ones: `Unknown block _imgg: did you mean _img?` |
| `$var` | The variable's type and size (`dict, 3 items`) and its value, printed like Python's `pprint` and coloured as Rich colours a repr. An undefined variable lists the variables that are defined at that point. |
| anything else | The value the same way. Text is rendered first, so `_help: "{{ beam.span }}"` shows the number. |

The panel is drawn over the page the `_help` is on, which is dimmed behind it, and is as
tall as its content. Several `_help` blocks on one page share one panel, in order. Help
too long for one page continues on extra pages inserted after that page. They aren't pages of your document, so they have no background.

This is how it looks on a letter page. Click a page to enlarge it.

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item}
```{image} ../_static/examples/help-blocks.png
:alt: The help panel showing _table and _vars
:class: ym-page-shot
```
+++
<p class="ym-page-caption"><code>_help: _table</code> and <code>_help: _vars</code></p>
:::

:::{grid-item}
```{image} ../_static/examples/help-values.png
:alt: The help panel showing a dict, a numpy array and a dataclass
:class: ym-page-shot
```
+++
<p class="ym-page-caption"><code>$combos</code>, <code>$moments</code> and <code>$section</code>, made in a <code>_py</code> block</p>
:::

:::{grid-item}
```{image} ../_static/examples/help-typos.png
:alt: The help panel suggesting _table and $beam for misspelt names
:class: ym-page-shot
```
+++
<p class="ym-page-caption"><code>_help: _tabel</code> and <code>_help: $bean</code></p>
:::

:::{grid-item}
```{image} ../_static/examples/help-continued.png
:alt: A continuation page of a long value
:class: ym-page-shot
```
+++
<p class="ym-page-caption">A long value continues on an inserted page</p>
:::
::::

`_help` is for writing only:

- `ym live` shows it.
- `ym convert`, and a render from Python, show it and warn that it is still in the
  document.
- `ym build` refuses a document that has one.

