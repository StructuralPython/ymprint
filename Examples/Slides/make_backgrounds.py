"""
Generates the vector PDF slide backgrounds used by slides.yml (1920 x 1080 pt, 16:9).

    uv run python make_backgrounds.py

Writes four single-page PDFs into backgrounds/:

    hero.pdf      title slide: navy, a faint drawing grid and a truss elevation
    section.pdf   section dividers: navy, with a beam and its moment diagram
    content.pdf   content slides: light paper, a title rule and a footer
    closing.pdf   closing slide: navy, centred

Everything is drawn with ReportLab, the same library YMPrint renders with, using the
fonts bundled with YMPrint.
"""
import pathlib

from reportlab.lib.colors import Color, HexColor
from reportlab.pdfgen.canvas import Canvas

from ymprint.config.font_registry import register_fonts

W, H = 1920, 1080
OUT = pathlib.Path(__file__).parent / "backgrounds"

# The slide margins in slides.yml: the content box is 1680 x 880 pt.
LEFT, RIGHT, TOP, BOTTOM = 120, 120, 90, 110

# Palette: drawing-office navy, steel blue and one warm accent.
NAVY = HexColor("#0E2238")
NAVY_LIGHT = HexColor("#16304D")
STEEL = HexColor("#5B8DB8")
AMBER = HexColor("#F2A541")
PAPER = HexColor("#F7F8FA")
RULE = HexColor("#D5DBE3")
MUTED = HexColor("#7A8797")

SANS = "Inter"
SANS_BOLD = "Montserrat-Bold"


def faded(color, alpha):
    return Color(color.red, color.green, color.blue, alpha=alpha)


def new_canvas(name):
    OUT.mkdir(exist_ok=True)
    c = Canvas(str(OUT / f"{name}.pdf"), pagesize=(W, H))
    c.setTitle(f"YMPrint slides background: {name}")
    return c


def fill(c, color, x=0, width=W):
    c.setFillColor(color)
    c.rect(x, 0, width, H, stroke=0, fill=1)


def grid(c, color, step=60, alpha=0.06):
    """A drawing-sheet grid, every 'step' points, heavier every fifth line."""
    c.saveState()
    c.setLineWidth(1)
    for i, x in enumerate(range(0, W + 1, step)):
        c.setStrokeColor(faded(color, alpha * (2 if i % 5 == 0 else 1)))
        c.line(x, 0, x, H)
    for i, y in enumerate(range(0, H + 1, step)):
        c.setStrokeColor(faded(color, alpha * (2 if i % 5 == 0 else 1)))
        c.line(0, y, W, y)
    c.restoreState()


def label(c, x, y, text, color, size=18, font=SANS_BOLD, anchor="left", tracking=3.0, upper=True):
    """Letter-spaced small text, as on a drawing title block."""
    if upper:
        text = text.upper()
    width = c.stringWidth(text, font, size) + tracking * (len(text) - 1)
    if anchor == "right":
        x -= width
    elif anchor == "center":
        x -= width / 2
    t = c.beginText(x, y)
    t.setFont(font, size)
    t.setCharSpace(tracking)
    t.setFillColor(color)
    t.textLine(text)
    c.drawText(t)


def accent_bar(c, x, y, width=96, height=8):
    c.setFillColor(AMBER)
    c.rect(x, y, width, height, stroke=0, fill=1)


def pin(c, x, y):
    p = c.beginPath()
    p.moveTo(x, y)
    p.lineTo(x - 22, y - 34)
    p.lineTo(x + 22, y - 34)
    p.close()
    c.drawPath(p, stroke=1, fill=0)
    c.line(x - 34, y - 42, x + 34, y - 42)


def truss(c, x0, y0, span, depth, panels, color, width=2.5):
    """A Pratt truss elevation on pin supports."""
    dx = span / panels
    middle = panels / 2
    c.saveState()
    c.setStrokeColor(color)
    c.setFillColor(color)
    c.setLineWidth(width)
    c.setLineJoin(1)
    c.line(x0, y0, x0 + span, y0)
    c.line(x0 + dx, y0 + depth, x0 + span - dx, y0 + depth)
    c.line(x0, y0, x0 + dx, y0 + depth)
    c.line(x0 + span, y0, x0 + span - dx, y0 + depth)
    for i in range(1, panels):
        x = x0 + i * dx
        c.line(x, y0, x, y0 + depth)
        if i < middle:
            c.line(x, y0 + depth, x + dx, y0)
        elif i > middle:
            c.line(x, y0 + depth, x - dx, y0)
    for i in range(panels + 1):
        c.circle(x0 + i * dx, y0, 5, stroke=0, fill=1)
        if 1 <= i <= panels - 1:
            c.circle(x0 + i * dx, y0 + depth, 5, stroke=0, fill=1)
    pin(c, x0, y0)
    pin(c, x0 + span, y0)
    c.restoreState()


def dimension(c, x0, x1, y, text, color, size=18):
    """A horizontal dimension line with ticks and a centred value."""
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(1.5)
    c.line(x0 - 20, y, x1 + 20, y)
    for x in (x0, x1):
        c.line(x - 8, y - 8, x + 8, y + 8)
        c.line(x, y - 16, x, y + 16)
    c.restoreState()
    label(c, (x0 + x1) / 2, y + 14, text, color, size=size, font=SANS, anchor="center", tracking=2)


def beam_and_moment(c, x0, y0, span, color, accent):
    """A simply supported beam under a uniform load, with its moment diagram below."""
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(2)
    for i in range(13):
        x = x0 + i * span / 12
        c.line(x, y0 + 80, x, y0 + 10)
        c.line(x, y0 + 10, x - 8, y0 + 24)
        c.line(x, y0 + 10, x + 8, y0 + 24)
    c.line(x0, y0 + 80, x0 + span, y0 + 80)
    pin(c, x0, y0 - 4)
    pin(c, x0 + span, y0 - 4)
    c.setLineWidth(6)
    c.line(x0, y0, x0 + span, y0)
    # The parabolic moment diagram, hanging below.
    base = y0 - 110
    p = c.beginPath()
    p.moveTo(x0, base)
    steps = 60
    for i in range(steps + 1):
        t = i / steps
        p.lineTo(x0 + t * span, base - 4 * 170 * t * (1 - t))
    p.close()
    c.setFillColor(faded(accent, 0.16))
    c.setStrokeColor(accent)
    c.setLineWidth(2.5)
    c.drawPath(p, stroke=1, fill=1)
    c.setStrokeColor(faded(color, 0.6))
    c.setLineWidth(1)
    c.line(x0, base, x0 + span, base)
    c.restoreState()
    label(c, x0 + span / 2, base - 225, "M = wL² / 8", accent, size=24, font=SANS,
          anchor="center", tracking=1, upper=False)


def header_dark(c, kicker):
    label(c, LEFT, H - 70, "YMPrint", PAPER, size=18)
    label(c, LEFT + 140, H - 70, kicker, faded(STEEL, 1), size=18, font=SANS)


def footer_dark(c, right_text):
    c.setStrokeColor(faded(STEEL, 0.35))
    c.setLineWidth(1)
    c.line(LEFT, 70, W - RIGHT, 70)
    label(c, LEFT, 38, "Structural Python", faded(STEEL, 1), size=16, font=SANS)
    label(c, W - RIGHT, 38, right_text, faded(STEEL, 1), size=16, font=SANS, anchor="right")


def detail_panel(c):
    """A lighter panel on the right, like a detail on a drawing sheet."""
    fill(c, NAVY_LIGHT, x=1200, width=W - 1200)
    c.setStrokeColor(faded(STEEL, 0.35))
    c.setLineWidth(1)
    c.line(1200, 0, 1200, H)


def make_hero():
    c = new_canvas("hero")
    fill(c, NAVY)
    grid(c, STEEL)
    detail_panel(c)
    truss(c, 1290, 470, 510, 150, 6, STEEL)
    dimension(c, 1290, 1800, 380, "8 000", faded(STEEL, 0.9))
    label(c, 1290, 820, "Detail 1", AMBER, size=18)
    label(c, 1290, 790, "Roof truss elevation", faded(PAPER, 0.75), size=16, font=SANS)
    accent_bar(c, LEFT, 520)
    header_dark(c, "Desktop publishing in YAML")
    footer_dark(c, "1920 × 1080  ·  vector PDF")
    c.showPage()
    c.save()


def make_section():
    c = new_canvas("section")
    fill(c, NAVY)
    grid(c, STEEL)
    detail_panel(c)
    beam_and_moment(c, 1300, 660, 500, STEEL, AMBER)
    label(c, 1300, 820, "Detail 2", AMBER, size=18)
    label(c, 1300, 790, "Simply supported beam, UDL", faded(PAPER, 0.75), size=16, font=SANS)
    accent_bar(c, LEFT, 520)
    header_dark(c, "Slides from YAML")
    footer_dark(c, "1920 × 1080  ·  vector PDF")
    c.showPage()
    c.save()


def make_content():
    c = new_canvas("content")
    fill(c, PAPER)
    # A navy band across the top with an amber tab.
    c.setFillColor(NAVY)
    c.rect(0, H - 14, W, 14, stroke=0, fill=1)
    c.setFillColor(AMBER)
    c.rect(LEFT, H - 14, 96, 14, stroke=0, fill=1)
    # The rule under the title frame (the title box ends 150 pt below the top margin).
    rule_y = H - TOP - 150 - 20
    c.setStrokeColor(RULE)
    c.setLineWidth(2)
    c.line(LEFT, rule_y, W - RIGHT, rule_y)
    c.setStrokeColor(AMBER)
    c.setLineWidth(4)
    c.line(LEFT, rule_y, LEFT + 96, rule_y)
    # Footer
    c.setStrokeColor(RULE)
    c.setLineWidth(1)
    c.line(LEFT, 70, W - RIGHT, 70)
    label(c, LEFT, 38, "YMPrint", NAVY, size=16)
    label(c, LEFT + 130, 38, "Structural Python", MUTED, size=16, font=SANS)
    label(c, W - RIGHT, 38, "Slides from YAML", MUTED, size=16, font=SANS, anchor="right")
    c.showPage()
    c.save()


def make_closing():
    c = new_canvas("closing")
    fill(c, NAVY)
    grid(c, STEEL)
    accent_bar(c, W / 2 - 48, 530)
    label(c, W / 2, H - 70, "YMPrint", PAPER, size=18, anchor="center")
    footer_dark(c, "ymprint.structuralpython.com")
    c.showPage()
    c.save()


if __name__ == "__main__":
    register_fonts()
    make_hero()
    make_section()
    make_content()
    make_closing()
    print(f"Wrote {', '.join(sorted(p.name for p in OUT.glob('*.pdf')))} to {OUT}")
