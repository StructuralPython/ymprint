# Fonts reference

YMPrint **bundles** a select set of font families so your documents render identically on any
machine — no system font installation required. Reference a family by name in
[`_style`](#cfg-style). A project can also [bring its own fonts](#fonts-project), and a
document can name [any font installed on the computer](#fonts-system).

## Using a font

<!-- snippet: after=sample-body.yml -->
```yaml
_style:
  body:
    font: NotoSans
  headings:
    font: AppleGaramond
```

```{image} /_static/snippets/reference-fonts-1.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 628px
```

The name is the family name (case-sensitive). Each bundled family ships with regular, bold,
italic, and bold-italic variants, so **bold** and *italic* inline formatting render
correctly. 

## Bundled families

| Family | Style | Good for |
| --- | --- | --- |
| `AppleGaramond` | Serif | Elegant headings and body text. |
| `DejaVuSans` | Sans-serif | A robust, wide-coverage default. |
| `DejaVuSansCondensed` | Sans-serif (condensed) | Fitting more text per line. |
| `DejaVuSansMono` | Monospace | Code and tabular figures (used for inline `code`). |
| `DejaVuSerif` | Serif | Long-form body text. |
| `DejaVuSerifCondensed` | Serif (condensed) | Dense serif layouts. |
| `Inter` | Sans-serif | Clean, modern UI-style text. |
| `Montserrat` | Sans-serif (geometric) | Strong, contemporary headings. |
| `NotoSans` | Sans-serif | Broad language coverage. |
| `NotoSerif` | Serif | Broad language coverage, serif. |
| `Playfair` | Serif (display) | High-contrast display headings. |
| `Poppins` | Sans-serif (geometric) | Friendly, rounded headings. |
| `Roboto` | Sans-serif | Neutral, highly legible body text. |

## Standard PDF fonts

The built-in defaults also use the standard PDF core fonts (Helvetica, Times, and Courier), which are
always available. You can name them directly:

<!-- snippet: after=sample-body.yml -->
```yaml
_style:
  body:
    font: Helvetica
  headings:
    font: Times 
```

```{image} /_static/snippets/reference-fonts-2.png
:alt: The snippet above, rendered by ymprint
:class: ym-snippet-shot
:width: 633px
```

The standard fonts cover Western European characters only. Bullet symbols are drawn in
`DejaVuSans` by default, and any symbol that a chosen bullet font can't draw falls back to
`DejaVuSans`, so bullets never render as black squares. For body text with Greek letters
or other symbols, choose a bundled font such as `DejaVuSans`.

## Inline code font

Inline `` `code` `` spans always render in `DejaVuSansMono` on a light-grey background,
independent of your body font, so code is always visually distinct.

(fonts-project)=
## Your project's own fonts

Put font files in a `fonts/` folder at the project root (next to the `*.ymprint.yml`), in
any subfolder, and name them like any other font. The project's fonts come first, so a
project font replaces a bundled or installed font of the same name. More folders, relative
to the project root, can be listed in `_style: fonts: dirs:`:

<!-- snippet: skip a project config; it draws nothing -->
```yaml
# report.ymprint.yml
_style:
  fonts:
    dirs: [../brand/fonts]
  body:
    font: Source Serif
```

Keeping a project's fonts in the project means its documents render the same on every
computer that builds them.

(fonts-system)=
## Fonts installed on the computer

A document can name any font installed on the computer it renders on:

<!-- snippet: skip fonts installed on Windows and macOS; the picture would show this computer's fallback -->
```yaml
_style:
  body:
    font: Segoe UI
  headings:
    font: Georgia-Bold
```

The PDF embeds the font, so readers see it whether or not they have it. A document that
names an installed font only *builds* on computers that have it, though; for documents
that others build, put the font in the [project](#fonts-project) instead.

ymprint looks in the operating system's font folders, and the fonts Windows lists in its
registry or Linux's fontconfig knows (`fc-list`):

| System | Folders |
| --- | --- |
| Windows | `%WINDIR%\Fonts`, `%LOCALAPPDATA%\Microsoft\Windows\Fonts` |
| macOS | `/System/Library/Fonts`, `/Library/Fonts`, `~/Library/Fonts` |
| Linux | `~/.local/share/fonts`, `~/.fonts`, `/usr/local/share/fonts`, `/usr/share/fonts` |

The `YMPRINT_FONT_DIRS` environment variable adds folders (separated by `;` on Windows and
`:` elsewhere). The first time a document names a font that isn't bundled, ymprint reads
the installed fonts' names (a second or two) and keeps what it found in its cache folder;
after that it only reads fonts that are new or changed.

## How a font is found

Every font a document names — in `_style` (including named `styles:`), in `_tablestyle`,
and in `<font name="…">` tags in its text or its partials — is looked for in this order, and
the first match is used:

1. the project's fonts;
2. the fonts bundled with ymprint;
3. the standard PDF fonts (Helvetica, Times, Courier, Symbol, ZapfDingbats);
4. the fonts installed on the computer.

Names match whatever their case and spacing: `Segoe UI`, `segoe ui` and `SegoeUI` are the
same family. A name can be:

- a **family**, such as `Segoe UI`: its regular, bold, italic and bold-italic faces are
  registered under that name as `Segoe UI`, `Segoe UI-Bold`, `Segoe UI-Italic` and
  `Segoe UI-BoldItalic`, so `**bold**` and `*italic*` use the real faces;
- a family and face, such as `Georgia-Bold` (`-Bold`, `-Italic`, `-Oblique`,
  `-BoldItalic`, `-BoldOblique`);
- one face by its full or PostScript name, such as `Arial Narrow` or `Ubuntu Light`.

A family with no bold face draws bold text in its regular face; the same for italic.

### Font files ymprint converts

ymprint embeds TrueType fonts. Two other kinds are converted once, with fontTools, and the
result kept in ymprint's cache folder:

- **OpenType fonts with PostScript outlines** (many `.otf` files): their outlines are
  converted to TrueType.
- **Variable fonts** (one file for every weight): the regular and bold weights, and italic
  where the font has it, are made into separate fonts, so bold text is truly bold.

Two kinds can't be used, and are drawn in the fallback font with a warning: fonts whose
licence doesn't allow embedding them in a PDF, and variable fonts with PostScript (CFF2)
outlines.

## When a font can't be found

A font that is nowhere — or can't be used — is drawn in **DejaVuSans**, and the render
warns, naming the font and where it was named:

```text
⚠ Font "Calibri" (_style.body.font) isn't in the project, ymprint or this computer. Drawn in DejaVuSans.
```

DejaVuSans has Greek, mathematical and other symbols, so nothing is lost but the look. The
warning suggests similar names when there are some, and comes back on every render until
the font is there.

`_style: fonts:` changes what happens:

<!-- snippet: skip font settings; they draw nothing on their own -->
```yaml
_style:
  fonts:
    fallback: NotoSans                 # draw missing fonts in NotoSans
    substitute: {Calibri: Carlito}     # always draw Calibri with Carlito
    strict: true                       # stop the render instead of falling back
```

| Key | Meaning |
| --- | --- |
| `dirs` | Font folders, relative to the project root, besides its `fonts/` folder. |
| `fallback` | The font that draws one that can't be found. Default `DejaVuSans`. |
| `substitute` | Fonts always drawn with another: `{named font: font that draws it}`. Carlito, for example, is a free font with Calibri's measurements, so lines break in the same places. |
| `strict` | Stop the render with an error, rather than falling back. `ym convert --strict-fonts` and `ym build --strict-fonts` do the same for one run. |

`fonts` is taken whole from the highest-priority layer that sets it (a document's
`fonts:` replaces the project's, rather than adding to it).

## Listing fonts: `ym fonts`

`ym fonts` lists the font families a document can name, in the order they're looked for,
with their faces, where they are and their format. Give part of a name to find a family:

```text
$ ym fonts ubu
Family  Faces                                                        Source  Format         Use
Ubuntu  Light, Regular, Medium, Bold, Light Italic, Italic, +2 more  system  TrueType .ttf  ✓
```

See [`ym fonts`](cli.md#ym-fonts) for its options.

### Font names in editors

The [document schema](../guide/editor-support.md) suggests font names wherever a font is
named (`font`, `fallback` and the values of `substitute`): the project's own fonts, the
bundled families and their faces, and the standard PDF fonts. Any other name is still
valid. Installed fonts are left out of the schema, because a project's schema file is shared
and they differ from computer to computer; YmStudio adds this computer's fonts itself.

