"""
Draws the pictures and PDFs the docs' snippets refer to (photo.png, site.png,
bbc_1966.png, cover.pdf, ...), so every snippet renders as written.

    uv run --with qrcode python tools/snippet_assets/make_assets.py

They are illustrations, not photographs: line drawings in the docs' palette.
"""
import pathlib
import shutil

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Polygon, Rectangle  # noqa: E402
import pymupdf as mu  # noqa: E402

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
NAVY, STEEL, AMBER, PAPER = "#0E2238", "#5B8DB8", "#F2A541", "#F7F8FA"


def canvas(width, height):
    fig, ax = plt.subplots(figsize=(width, height), dpi=150)
    fig.patch.set_facecolor(PAPER)
    ax.set_facecolor(PAPER)
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


def save(fig, *names):
    for name in names:
        path = HERE / name
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, facecolor=fig.get_facecolor(), bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def beam_photo():
    """photo.png: a beam elevation with its load, supports and a dimension."""
    fig, ax = canvas(6, 2.6)
    ax.add_patch(Rectangle((0, 0), 10, 0.45, color=NAVY))
    for x in [i * 10 / 14 for i in range(15)]:
        ax.annotate("", (x, 0.5), (x, 1.5), arrowprops=dict(arrowstyle="->", color=AMBER, lw=1.6))
    ax.plot([0, 10], [1.5, 1.5], color=AMBER, lw=1.6)
    for x in (0, 10):
        ax.add_patch(Polygon([(x, 0), (x - 0.4, -0.7), (x + 0.4, -0.7)], closed=True,
                             fill=False, edgecolor=NAVY, lw=1.6))
    ax.annotate("", (0, -1.2), (10, -1.2), arrowprops=dict(arrowstyle="<->", color=STEEL, lw=1.2))
    ax.text(5, -1.05, "6 000", ha="center", va="bottom", color=STEEL, fontsize=10)
    ax.text(5, 1.75, "w = 12.5 kN/m", ha="center", color=NAVY, fontsize=11)
    ax.set_xlim(-0.8, 10.8)
    ax.set_ylim(-1.6, 2.2)
    save(fig, "photo.png")


def stair_site():
    """site.png: a stair section, for the north stairwell."""
    fig, ax = canvas(5, 3.4)
    points = [(0, 0)]
    for i in range(8):
        x, y = points[-1]
        points += [(x, y + 0.6), (x + 0.9, y + 0.6)]
    ax.plot(*zip(*points), color=NAVY, lw=2.2)
    x_end, y_end = points[-1]
    ax.fill_between([0, x_end], [-0.25, y_end - 0.25], [-0.6, y_end - 0.6], color=STEEL, alpha=0.25)
    ax.plot([0.2, x_end + 0.2], [1.2, y_end + 1.2], color=AMBER, lw=2)
    for i in range(0, 8, 2):
        x = 0.2 + i * 0.9
        ax.plot([x, x], [(i + 1) * 0.6, 1.2 + (x - 0.2) * 0.6 / 0.9], color=AMBER, lw=1)
    ax.text(x_end / 2 - 1.2, y_end + 0.9, "Handrail: loose at level 2", color=NAVY, fontsize=10)
    ax.set_xlim(-0.5, x_end + 0.8)
    ax.set_ylim(-1, y_end + 1.6)
    save(fig, "site.png")


def atlas_console():
    """bbc_1966.png: a line drawing of a 1960s computer console."""
    fig, ax = canvas(5.4, 3.2)
    ax.set_facecolor("#ECE7DA")
    fig.patch.set_facecolor("#ECE7DA")
    ink = "#3B3A36"
    for x in (0, 2.2):
        ax.add_patch(Rectangle((x, 0), 2, 3.6, fill=False, edgecolor=ink, lw=1.8))
        ax.add_patch(Rectangle((x + 0.35, 2.0), 0.55, 0.55, fill=False, edgecolor=ink, lw=1.4))
        ax.add_patch(Rectangle((x + 1.1, 2.0), 0.55, 0.55, fill=False, edgecolor=ink, lw=1.4))
        for r in range(3):
            ax.plot([x + 0.3, x + 1.7], [0.6 + r * 0.35] * 2, color=ink, lw=1)
    ax.add_patch(FancyBboxPatch((4.6, 0), 2.8, 1.4, boxstyle="round,pad=0.02", fill=False,
                                edgecolor=ink, lw=1.8))
    for r in range(3):
        for c in range(8):
            ax.add_patch(plt.Circle((4.9 + c * 0.32, 0.4 + r * 0.32), 0.08, color=ink))
    ax.add_patch(Rectangle((5.0, 1.6), 2.0, 1.4, fill=False, edgecolor=ink, lw=1.8))
    ax.text(5.15, 2.55, "READY", family="monospace", color=ink, fontsize=11)
    ax.set_xlim(-0.3, 7.7)
    ax.set_ylim(-0.3, 3.9)
    save(fig, "bbc_1966.png", "images/bbc_1966.png")


def qr():
    import qrcode

    image = qrcode.make("https://ymprint.structuralpython.com", border=2)
    image.save(HERE / "images" / "qr.png")


def base_plate():
    """
    _drawings/base-plate.svg: a column base plate as ymdraw saves it, its picture
    and its geometry (<metadata id="ymdraw-geometry">), for the `_drawing` snippets:
    the plate and the column are polygons, the bolts ellipses (one marked B1),
    the centre lines red linestrings.
    """
    import json

    size, edge, bolt_r = 350.0, 50.0, 12.0  # mm
    d, bf, tf, tw = 257.0, 204.0, 15.7, 8.9  # the column, a W250x67
    c = size / 2
    x0, x1, y0, y1 = c - bf / 2, c + bf / 2, c - d / 2, c + d / 2
    column = [
        (x0, y0), (x1, y0), (x1, y0 + tf), (c + tw / 2, y0 + tf), (c + tw / 2, y1 - tf),
        (x1, y1 - tf), (x1, y1), (x0, y1), (x0, y1 - tf), (c - tw / 2, y1 - tf),
        (c - tw / 2, y0 + tf), (x0, y0 + tf),
    ]
    bolts = [(edge, edge), (size - edge, edge), (size - edge, size - edge), (edge, size - edge)]
    red, black = "#e03131", "#1e1e1e"
    centre_lines = [[(c, -15.0), (c, size + 15.0)], [(-15.0, c), (size + 15.0, c)]]

    def shape(geometry_type, **fields):
        return {"type": geometry_type, "line_color": black, "fill_color": "transparent", "fill_style": "solid",
                "line_weight": 0.35, "opacity": 1.0, **fields}

    # Geometry: y up from the plate's lower left. The picture: y down.
    shapes = [shape("polygon", kind="rectangle", points=[(0, 0), (size, 0), (size, size), (0, size)], id="plate")]
    shapes.append(shape("line", kind="line", points=column, closed=True, id="column", properties={"mark": "C1"}))
    for i, (x, y) in enumerate(bolts, 1):
        shapes.append(shape("ellipse", kind="ellipse", center=(x, y), radii=(bolt_r, bolt_r), id=f"bolt{i}",
                            properties={"mark": f"B{i}", "size": "M24"}))
    for i, line in enumerate(centre_lines, 1):
        shapes.append(shape("line", kind="line", points=line, id=f"cl{i}", line_type="center",
                            **{"line_color": red, "line_weight": 0.18}))
    meta = json.dumps({"version": 1, "units": "mm", "shapes": shapes})

    flip = lambda pts: " ".join(f"{x:g},{size - y:g}" for x, y in pts)  # noqa: E731
    pad, scale = 30.0, 5.0
    view = size + 2 * pad
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{view / scale:g}mm" height="{view / scale:g}mm" '
        f'viewBox="{-pad:g} {-pad:g} {view:g} {view:g}" data-ymdraw="1" data-ymdraw-scale="1:5" '
        'data-ymdraw-unit="mm">',
        f'<g fill="none" stroke="{black}" stroke-width="1.75">',
        f'<rect x="0" y="0" width="{size:g}" height="{size:g}"/>',
        f'<polygon points="{flip(column)}" fill="#dbe4ee"/>',
        *(f'<circle cx="{x:g}" cy="{size - y:g}" r="{bolt_r:g}"/>' for x, y in bolts),
        "</g>",
        f'<g stroke="{red}" stroke-width="0.9" stroke-dasharray="24 6 4 6">',
        *(f'<polyline points="{flip(line)}" fill="none"/>' for line in centre_lines),
        "</g>",
        f'<text x="{edge + 18:g}" y="{size - edge - 14:g}" font-family="Helvetica" font-size="18" '
        f'fill="{black}">B1</text>',
        f'<metadata id="ymdraw-geometry">{meta}</metadata>',
        "</svg>",
    ]
    out = HERE / "_drawings" / "base-plate.svg"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")


def pdfs():
    """cover.pdf for the cover template; background.pdf from the PDF Backgrounds example."""
    doc = mu.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(mu.Rect(0, 0, 595, 300), color=None, fill=mu.utils.getColor("white"))
    navy = tuple(int(NAVY[i:i + 2], 16) / 255 for i in (1, 3, 5))
    amber = tuple(int(AMBER[i:i + 2], 16) / 255 for i in (1, 3, 5))
    page.draw_rect(mu.Rect(0, 0, 595, 120), color=None, fill=navy)
    page.draw_rect(mu.Rect(54, 120, 150, 126), color=None, fill=amber)
    page.insert_text((54, 70), "NORTHGATE STRUCTURAL", fontsize=11, fontname="hebo", color=(1, 1, 1))
    page.insert_text((54, 86), "Cover page background", fontsize=8, fontname="helv", color=(0.8, 0.85, 0.9))
    page.draw_line((54, 800), (541, 800), color=(0.8, 0.83, 0.87), width=0.75)
    doc.save(HERE / "cover.pdf")
    shutil.copy(ROOT / "Examples" / "PDF Backgrounds" / "background.pdf", HERE / "background.pdf")
    shutil.copy(ROOT / "Examples" / "YMPrint blocks" / "catpuccin.png", HERE / "catpuccin.png")


if __name__ == "__main__":
    beam_photo()
    stair_site()
    atlas_console()
    qr()
    pdfs()
    base_plate()
    print("assets written to", HERE)
