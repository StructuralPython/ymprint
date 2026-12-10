"""
The `_help` block: help for a block, or a look at a value, drawn as a panel over
the page while a document is being written.

    - _help:            # every block and document key
    - _help: _table     # help for one block or key
    - _help: $beam      # a value: its type, size and contents

The block adds a zero-size marker to the story. When the marker is drawn it records
its help on the canvas, under the page number, and when the page ends the doc template
calls `draw_help_pages`, which draws one modal over the page for every `_help` on it.
Help that doesn't fit continues on extra pages inserted after the page; they aren't
document pages, so they get no background and don't count in page numbers.

`ym live` shows the modal, `ym convert` (and a render from Python) warns that a
`_help` is left in, and `ym build` refuses the document.
"""
from __future__ import annotations

import difflib
import inspect
import pathlib
import pprint
import re
import warnings
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Frame, Paragraph, XPreformatted

from ..content_checks import check_for_variable
from ..errors import BlockError
from .help_texts import HELP_TEXTS
from .registry import BLOCK_CODE_PATTERN, parse_block_key

# The canvas attribute holding {page number: [section, ...]} until the page ends.
HELP_PAGES_ATTR = "_ym_help_pages"

LIST_WORDS = {"", "blocks"}

LEFT_IN_WARNING = (
    "{source} has a `_help` block. It is for writing the document only: remove it "
    "before publishing (`ym build` refuses documents that still have one)."
)

# The look: a Rich Panel in a dark terminal, in xterm-256 colours.
BG = colors.HexColor("#1A1823")
FG = colors.HexColor("#E4E0EA")
DIM = colors.HexColor("#8C8799")
BORDER = colors.HexColor("#FF5FAF")
BORDER_DIM = colors.HexColor("#5F5A6E")
ACCENT = colors.HexColor("#FF5FAF")
YELLOW = colors.HexColor("#FFD75F")


# --- the block ------------------------------------------------------------------


def convert_help_block(block_key: str, block_value, context: dict) -> list:
    """
    Shows help over the page while you write: `_help:` lists every block, `_help: _img`
    explains one block or document key, and `_help: $var` (or any other value) shows
    the value. Remove it before `ym build`, which refuses documents that have one.
    """
    _check_mode(block_key, context)
    page_width, page_height = context["doctemplate"]["ymprint"].page_dims
    section = help_section(block_value, context, Metrics(page_width, page_height))
    return [HelpMarker(section)]


# The block reads `$name` itself, so it can show the variable's name.
convert_help_block.raw_value = True


def _check_mode(block_key: str, context: dict) -> None:
    event = context.get("render_event")
    mode = event.mode if event is not None else "api"
    if mode == "build":
        raise BlockError(
            block_key,
            "`_help` is for writing a document, so `ym build` doesn't build documents "
            "that have one. Remove it, or look at it with `ym live`.",
        )
    if mode == "live" or event is None:
        return
    source = event.source.name if event.source is not None else "The document"
    message = LEFT_IN_WARNING.format(source=source)
    if message in event.warnings:
        return
    event.warnings.append(message)
    if mode == "api":
        # Point at the caller's code, not at ymprint's own frames.
        warnings.warn(message, skip_file_prefixes=(str(pathlib.Path(__file__).parents[1]),))


# --- what to show ---------------------------------------------------------------
#
# A section is {"title": str, "items": [...]}, where an item is one of
#   ("text", str)            a paragraph of plain text
#   ("label", str)           a small label, e.g. "Keys"
#   ("type", str)            a value's type and size, e.g. "dict, 3 items"
#   ("key", name, meaning)   a name and what it means
#   ("pre", str)             preformatted text (examples, values)


def help_section(value, context: dict, metrics: "Metrics") -> dict:
    """Returns the section `_help: value` shows."""
    if value is None or (isinstance(value, str) and value.strip() in LIST_WORDS):
        return block_list(context["blocks"])
    if isinstance(value, str) and value.strip().startswith("_"):
        parsed = parse_block_key(value.strip())
        code = parsed[0] if parsed is not None else value.strip()
        if code in context["blocks"] or code in HELP_TEXTS:
            return block_help(code, context["blocks"])
        if BLOCK_CODE_PATTERN.match(code):
            return unknown_block(code, context["blocks"])
    if check_for_variable(value, context):
        from ..variables import VariableError, resolve

        try:
            found = resolve(value, context["vars"])
        except KeyError as exc:
            return unknown_variable(exc.args[0], context["vars"])
        except VariableError as exc:
            return {"title": value, "items": [("text", str(exc))]}
        return value_section(value, found, metrics)
    from . import retrieve_block_variables
    from ..content_converters import render_template

    value = retrieve_block_variables(value, context)
    if isinstance(value, str):
        value = render_template(value, context["vars"])
    return value_section("Value", value, metrics)


def _builtin(code: str):
    from .builtin import BUILTIN_BLOCKS

    return BUILTIN_BLOCKS.get(code)


def _help_text(code: str, blocks) -> dict | None:
    """The built-in help for 'code', unless an app has its own block there."""
    text = HELP_TEXTS.get(code)
    if text is None:
        return None
    if text["kind"] == "block" and code in blocks and blocks.get(code) is not _builtin(code):
        return None
    return text


def _docstring(code: str, blocks) -> str | None:
    """
    The docstring of the converter for 'code'. A block from an installed plugin
    is a LazyBlock until its first call: it is loaded here so that its own
    docstring shows, not LazyBlock's. A plugin that fails to load shows why.
    """
    from ..plugins import LazyBlock

    convert = blocks.get(code)
    if isinstance(convert, LazyBlock):
        try:
            convert = convert.load()
        except BlockError as err:
            return str(err)
    return inspect.getdoc(convert)


def _keys(code: str, blocks) -> list[tuple[str, str]]:
    """The keys 'code's value takes: from its model when it has one."""
    from ..plugins import LazyBlock
    from .models import help_keys

    convert = blocks.get(code)
    if isinstance(convert, LazyBlock):
        try:
            convert = convert.load()
        except BlockError:
            return []
    text = _help_text(code, blocks)
    keys = help_keys(getattr(convert, "ym_schema", None)) if convert is not None else None
    if keys is not None:
        return keys
    return list(text.get("keys", [])) if text is not None else []


def summary(code: str, blocks) -> str:
    text = _help_text(code, blocks)
    if text is not None:
        return text["summary"]
    doc = _docstring(code, blocks) if code in blocks else None
    return doc.strip().splitlines()[0] if doc else ""


def block_list(blocks) -> dict:
    items: list = [("label", "Blocks")]
    items += [("key", code, summary(code, blocks)) for code in sorted(blocks.codes())]
    items.append(("label", "Document keys"))
    items += [
        ("key", code, text["summary"])
        for code, text in sorted(HELP_TEXTS.items())
        if text["kind"] == "key"
    ]
    items.append(("text", "Write _help: _name for one of them, e.g. _help: _img."))
    return {"title": "Blocks and document keys", "items": items}


def block_help(code: str, blocks) -> dict:
    text = _help_text(code, blocks)
    if text is not None:
        title = code if text["kind"] == "block" else f"{code} (document key)"
        items: list = [("text", text["summary"])]
        keys = _keys(code, blocks) if text["kind"] == "block" else text["keys"]
        if keys:
            items.append(("label", "Keys"))
            items += [("key", name, meaning) for name, meaning in keys]
        items += [("label", "Example"), ("pre", text["example"])]
        return {"title": title, "items": items}
    doc = _docstring(code, blocks)
    keys = _keys(code, blocks)
    if not doc and not keys:
        return {"title": code, "items": [("text", f"{code} has no help: its function has no docstring.")]}
    items = [("pre", doc)] if doc else []
    if keys:
        items.append(("label", "Keys"))
        items += [("key", name, meaning) for name, meaning in keys]
    return {"title": code, "items": items}


def unknown_block(code: str, blocks) -> dict:
    known = sorted(set(blocks.codes()) | set(HELP_TEXTS))
    matches = difflib.get_close_matches(code, known, n=3, cutoff=0.6)
    if matches:
        guess = " or ".join(matches)
        message = f"Unknown block {code}: did you mean {guess}?"
    else:
        message = f"Unknown block {code}: no block or document key has that name."
    return {
        "title": f"Unknown block {code}",
        "items": [("text", message), ("text", "Write _help: with no value to list them all.")],
    }


def unknown_variable(name: str, variables: dict) -> dict:
    names = sorted(n for n in variables if isinstance(n, str) and not n.startswith("_"))
    matches = difflib.get_close_matches(name, names, n=3, cutoff=0.6)
    items: list = [("text", f"No variable {name!r} is defined at this point of the document.")]
    if matches:
        items.append(("text", "Did you mean " + " or ".join(f"${m}" for m in matches) + "?"))
    items += [("label", "Variables defined here"), ("pre", ", ".join(names) or "(none)")]
    return {"title": f"${name}", "items": items}


def describe(value) -> str:
    """'dict, 3 items', 'str, 12 characters', 'numpy.ndarray, shape (3, 4)'."""
    kind = type(value)
    if kind.__module__.startswith("ruamel"):
        # YAML mappings and lists: to the author they are a dict and a list.
        kind = dict if isinstance(value, dict) else list if isinstance(value, list) else kind
    name = kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__.split('.')[0]}.{kind.__qualname__}"
    shape = getattr(value, "shape", None)
    if isinstance(shape, tuple):
        return f"{name}, shape {shape}"
    try:
        size = len(value)
    except Exception:
        return name
    unit = "character" if isinstance(value, str) else "item"
    return f"{name}, {size} {unit}{'' if size == 1 else 's'}"


def plain(value):
    """
    Returns 'value' with YAML's mappings and sequences (ruamel's CommentedMap and
    CommentedSeq) turned into plain dicts and lists, all the way down. pprint only
    lays out the plain types; a subclass with its own repr prints on one line.
    """
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def value_section(title: str, value, metrics: "Metrics") -> dict:
    # Formatted now, so a later block that changes the value doesn't change what is shown.
    if isinstance(value, str):
        text = value
    else:
        text = pprint.pformat(plain(value), width=metrics.chars - 2, sort_dicts=False)
    return {"title": title, "items": [("type", describe(value)), ("pre", text)]}


# --- drawing ----------------------------------------------------------------------


class HelpMarker(Flowable):
    """Takes no space; records its help for the page it is drawn on."""

    # Containers (KeepInFrame, as slides use) skip zero-height flowables without this.
    _ZEROSIZE = True

    def __init__(self, section: dict):
        super().__init__()
        self.section = section

    def wrap(self, available_width, available_height):
        return 0, 0

    def draw(self):
        canvas = self.canv
        pages = canvas.__dict__.setdefault(HELP_PAGES_ATTR, {})
        pages.setdefault(canvas.getPageNumber(), []).append(self.section)


class Metrics:
    """The panel's sizes for a page, scaled from its size."""

    def __init__(self, page_width: float, page_height: float):
        self.page_width, self.page_height = page_width, page_height
        self.size = max(8.0, min(page_width, page_height * 0.8) / 50)
        self.inset = 0.09 * min(page_width, page_height)
        # Everything is set in Courier, like a terminal: one size, one line height.
        self.mono = self.size * 0.9
        self.line = self.mono * 1.3
        self.cell = self.mono * 0.6  # Courier is 0.6 em wide.
        self.pad_x, self.pad_y = self.cell * 3, self.line * 1.5
        self.set_box(page_height - 2 * self.inset)

    def set_box(self, height: float) -> None:
        """Sets the panel's height, centred on the page, and the frame inside it."""
        width = self.page_width - 2 * self.inset
        x, y = self.inset, (self.page_height - height) / 2
        self.box = (x, y, width, height)
        # The border runs through the middle of the outer character cells; the
        # content keeps two cells and a line clear of it, as a Rich Panel does.
        self.border = (x + self.cell / 2, y + self.line / 2, width - self.cell, height - self.line)
        self.frame = (x + self.pad_x, y + self.pad_y, width - 2 * self.pad_x, height - 2 * self.pad_y)
        self.chars = max(20, int(self.frame[2] / self.cell))

    def fit(self, story: list) -> None:
        """Shrinks the panel to the story's height, as a Rich Panel fits its content."""
        width, room = self.frame[2], self.frame[3]
        needed = 0.0
        for flowable in story:
            needed += flowable.wrap(width, room)[1]
            needed += flowable.getSpaceBefore() + flowable.getSpaceAfter()
            if needed > room:
                return
        # A little slack for the frame's own rounding.
        self.set_box(needed + 2 * self.pad_y + self.line * 0.5)


def _styles(m: Metrics) -> dict:
    def style(name, font="Courier", color=FG, **extra):
        return ParagraphStyle(
            f"help-{name}", fontName=font, fontSize=m.mono, leading=m.line, textColor=color, **extra
        )

    return {
        "text": style("text", spaceAfter=m.line * 0.4),
        "label": style("label", "Courier-Bold", YELLOW, spaceBefore=m.line * 0.4),
        "type": style("type", "Courier-Oblique", DIM, spaceAfter=m.line * 0.3),
        "key": style("key", leftIndent=m.cell * 4, firstLineIndent=-m.cell * 2),
        "pre": style("pre", leftIndent=m.cell * 2, spaceBefore=m.line * 0.3, spaceAfter=m.line * 0.5),
    }


class SectionRule(Flowable):
    """A section title as a Rich Rule: `── _img ──────────`."""

    def __init__(self, title: str, m: Metrics):
        super().__init__()
        self.title, self.m = title, m

    def wrap(self, available_width, available_height):
        self.width = available_width
        return available_width, self.m.line * 1.8

    def draw(self):
        m, canvas = self.m, self.canv
        baseline = m.line * 0.5
        middle = baseline + m.mono * 0.3
        text = f" {self.title} "
        start = m.cell * 2
        end = start + canvas.stringWidth(text, "Courier-Bold", m.mono)
        canvas.setStrokeColor(BORDER_DIM)
        canvas.setLineWidth(max(0.5, m.size * 0.07))
        canvas.line(0, middle, start, middle)
        canvas.line(end, middle, self.width, middle)
        canvas.setFillColor(ACCENT)
        canvas.setFont("Courier-Bold", m.mono)
        canvas.drawString(start, baseline, text)


# Rich's repr highlighting, roughly: strings, numbers, constants and brackets.
REPR_TOKENS = re.compile(
    r"""(?P<str>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")"""
    r"""|(?P<num>(?<![\w.])-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?(?!\w))"""
    r"""|(?P<true>\b(?:True|true)\b)|(?P<false>\b(?:False|false)\b)|(?P<none>\b(?:None|null)\b)"""
    r"""|(?P<brace>[{}\[\]()])"""
)
REPR_FONTS = {
    "str": ("Courier", "#87D787"),
    "num": ("Courier-Bold", "#5FD7FF"),
    "true": ("Courier-Oblique", "#87FF87"),
    "false": ("Courier-Oblique", "#FF5F5F"),
    "none": ("Courier-Oblique", "#D787FF"),
    "brace": ("Courier-Bold", None),
}


def highlight(text: str, chars: int) -> str:
    """'text' as XPreformatted markup, highlighted and hard-wrapped at 'chars'."""
    lines = []
    for line in text.split("\n"):
        spans, at = [], 0
        for match in REPR_TOKENS.finditer(line):
            spans.append((line[at:match.start()], None))
            spans.append((match.group(), match.lastgroup))
            at = match.end()
        spans.append((line[at:], None))
        out, column = [], 0
        for piece, kind in spans:
            while piece:
                if column == chars:
                    out.append("\n")
                    column = 0
                chunk, piece = piece[: chars - column], piece[chars - column :]
                column += len(chunk)
                if kind is None:
                    out.append(escape(chunk))
                else:
                    font, color = REPR_FONTS[kind]
                    color = f' color="{color}"' if color else ""
                    out.append(f'<font name="{font}"{color}>{escape(chunk)}</font>')
        lines.append("".join(out))
    return "\n".join(lines)


def _flowables(sections: list[dict], m: Metrics) -> list:
    styles = _styles(m)
    story = []
    for section in sections:
        story.append(SectionRule(section["title"], m))
        for item in section["items"]:
            kind = item[0]
            if kind == "text":
                story.append(Paragraph(escape(item[1]), styles["text"]))
            elif kind == "type":
                story.append(Paragraph(escape(item[1]), styles["type"]))
            elif kind == "label":
                story.append(Paragraph(escape(item[1]), styles["label"]))
            elif kind == "key":
                name, meaning = escape(item[1]), escape(item[2])
                story.append(Paragraph(
                    f'<font name="Courier-Bold" color="#5FD7FF">{name}</font>&nbsp;&nbsp;{meaning}',
                    styles["key"],
                ))
            elif kind == "pre":
                width = m.chars - 2  # less the indent
                story.append(XPreformatted(highlight(item[1], width), styles["pre"]))
    return story


def _draw_modal(canvas, m: Metrics, continued: bool) -> None:
    x, y, width, height = m.box
    canvas.saveState()
    # Dim the page, then the panel: a terminal-dark box with a rounded border.
    canvas.setFillColor(colors.Color(0, 0, 0, alpha=0.45))
    canvas.rect(0, 0, m.page_width, m.page_height, stroke=0, fill=1)
    canvas.setFillColor(BG)
    canvas.roundRect(x, y, width, height, m.cell, stroke=0, fill=1)
    bx, by, bw, bh = m.border
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(max(0.75, m.size * 0.1))
    canvas.roundRect(bx, by, bw, bh, m.cell * 1.2, stroke=1, fill=0)
    # The title and subtitle sit in the border, centred, with a space either side.
    _border_text(canvas, m, by + bh, " HELP (continued) " if continued else " HELP ", "Courier-Bold", ACCENT)
    _border_text(canvas, m, by, " remove before ym build ", "Courier-Oblique", DIM)
    canvas.restoreState()


def _border_text(canvas, m: Metrics, line_y: float, text: str, font: str, color) -> None:
    text_width = canvas.stringWidth(text, font, m.mono)
    left = m.page_width / 2 - text_width / 2
    canvas.setFillColor(BG)
    canvas.rect(left, line_y - m.line / 2, text_width, m.line, stroke=0, fill=1)
    canvas.setFillColor(color)
    canvas.setFont(font, m.mono)
    canvas.drawString(left, line_y - m.mono * 0.3, text)


def _fill(frame: Frame, story: list, canvas, note_style: ParagraphStyle) -> None:
    """Adds as much of 'story' to 'frame' as fits, splitting where it can."""
    while story:
        if frame.add(story[0], canvas, trySplit=1):
            story.pop(0)
            continue
        parts = frame.split(story[0], canvas)
        if len(parts) > 1:
            story[0:1] = parts
            continue
        if frame._atTop:
            # Too large to show on any page; say so rather than loop.
            story[0] = Paragraph("(too large to show here)", note_style)
            if not frame.add(story[0], canvas):
                story.pop(0)
            continue
        return


def draw_help_pages(canvas) -> None:
    """
    Draws the modal over the page that is ending, if a `_help` is on it, and any
    continuation pages after it. Called by the doc template when a page ends.
    """
    pages = canvas.__dict__.get(HELP_PAGES_ATTR)
    if not pages:
        return
    sections = pages.pop(canvas.getPageNumber(), None)
    if not sections:
        return
    page_width, page_height = canvas._pagesize
    m = Metrics(page_width, page_height)
    story = _flowables(sections, m)
    note_style = _styles(m)["text"]
    full_height = m.box[3]
    continued = False
    while True:
        m.set_box(full_height)
        m.fit(story)
        _draw_modal(canvas, m, continued)
        frame = Frame(*m.frame, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        _fill(frame, story, canvas, note_style)
        if not story:
            return
        # The rest goes on an inserted page; the doc template ends the last one.
        canvas.showPage()
        continued = True
