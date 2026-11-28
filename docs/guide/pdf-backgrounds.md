# PDF backgrounds

You can design a template in any tool that exports PDF — a page layout program, a form
designer, even a word processor — and use it as the **background** for your YMPrint
document. Your rendered content is overlaid on top of the background's content, giving the
illusion of a sophisticated page-layout workflow while you keep writing plain YAML.

## Using a background

Give a [page template](#cfg-doc) a `background` pointing at a PDF file:

```yaml
_doc:
  templates:
    default:
      margins: {top: 72.0, left: 72.0, right: 72.0, bottom: 72.0}
      background:
        filepath: background.pdf
        relative-to: source

Custom styling with PDF backgrounds:
  - >
    Your content is overlaid on top of the existing background content. The background
    can carry your letterhead, borders, watermarks, and form fields.
```

```{image} /_static/snippets/guide-pdf-backgrounds-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

`relative-to` may be `source` (resolve the path against the report file), `config`
(against the project config directory) or `cwd` (against the directory `ym` runs in).
Without `relative-to`, the path resolves against the file that declares the background: the
report, or the config file. See [the path rule](data-sources.md#one-path-rule). Each page rendered with a template is composited
over its background; when a background PDF has multiple pages, they are matched by page
number.

A background that doesn't exist is reported with the template's name, the path as written and
where it resolved to. [`ym live`](../reference/cli.md#ym-live) watches every background in
play, so saving a new letterhead from your design tool refreshes the preview, and
[`ym build`](building-projects.md) rebuilds the documents that use a background when its
contents change.

:::{tip}
Give a cover or title page its own background by defining a **separate page template** with
its own `background` and switching to the body template with `_pagebreak` — useful when the
first page differs from the rest. See [Configuration → Document template](#cfg-doc).
:::

## Auto-populated form fields

One of the original design intents of [document variables](variables.md) is to fill PDF
form fields dynamically. A form field is **automatically populated when a document variable
name exactly matches the field name**. After filling, the form fields are **flattened** so
the values look like normal, static PDF content.

```yaml
_doc:
  templates:
    default:
      margins: {top: 72.0, left: 72.0, right: 72.0, bottom: 72.0}
      background:
        filepath: background.pdf
        relative-to: source
_vars:
  project_no: NS-2026-114
  client: Riverside Developments
  site: 99 Sycamore Street, Vancouver
  fee_estimate: $4,434.04

Auto-populated PDF form fields from variables:
  - >
    The form fields named project_no, client, site and fee_estimate in
    background.pdf are filled from the variables above and then flattened.
```

```{image} /_static/snippets/guide-pdf-backgrounds-2.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 794px
```

This lets you build documents with dynamic headers — reference numbers, addresses,
totals — that update automatically from your variables. The
[PDF backgrounds example](../examples.md#pdf-backgrounds) shows a letterhead whose title
block is filled this way.

## Avoiding accidental fills

Because matching is by name, a variable can fill a field you didn't intend to. To prevent
that:

- **Namespace your field names.** Adopt a naming convention for form fields that your
  ordinary variable names will never match.
- **Or avoid form fields** in the background entirely and rely purely on overlaid content.
