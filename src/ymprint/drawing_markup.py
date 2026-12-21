"""
A ymdraw drawing as PDF markup: `_drawing` with `export: <file>.pdf` writes,
when the document is built with `ym build`, a one-page PDF to the build folder
whose page is the sheet the drawing was drawn over (its PDF underlay's page,
whole) or a blank page (the drawing's page, or the drawing's own size), with
everything drawn on it as PDF annotations, so it can be opened, checked and
added to in a PDF markup tool:

- lines and polylines: Line and PolyLine annotations (an arrow's heads as
  line endings); closed lines and diamonds: Polygon; rectangles: Square (a
  turned one: Polygon); ellipses: Circle (a turned one: Polygon); freehand: Ink;
- text: FreeText, without a border;
- leaders and callouts: FreeText with a callout line and an open arrow at its
  tip, the box or circle drawn round the note;
- dimensions: a Line annotation with open arrows at both ends (/IT
  /LineDimension, the value in its contents), a Line for each extension line,
  and the value as FreeText.

Pictures are left out. Each annotation's appearance is written here, not left
to the PDF library, so it looks as the drawing prints: square line ends,
mitred corners, the drawing's linetypes and lineweights, open arrowheads
(the line and two barbs, never filled).
Each carries the drawing's element id (/NM), "ymdraw" as its author and what
it was drawn as in its subject.

ymdraw (0.7 and later) writes what is drawn into the SVG when it saves (a
<metadata id="ymdraw-markup"> holding JSON, in the SVG's coordinates; see
ymdraw's markupExport.ts).
"""
from __future__ import annotations

import html
import json
import math
import pathlib
import re
import xml.etree.ElementTree as ET
from typing import Callable, Iterable, Optional

import pymupdf as mu

from .errors import YmprintAuthoringError

MARKUP_ID = "ymdraw-markup"
PT_PER_MM = 72 / 25.4
PT_PER_PX = 0.75  # one scene pixel (1/96 in) in points
MM_PER_PX = 25.4 / 96
AUTHOR = "ymdraw"
# Points a turned ellipse is drawn through, as a Polygon.
ELLIPSE_POINTS = 72
KAPPA = 0.5522847498  # a quarter circle as a cubic Bézier
# An arrowhead's width for its length: 30° between the barbs, as ymdraw draws them.
HEAD_SPREAD = 2 * math.tan(math.radians(15))
# A dimension's gap between what it measures and its extension lines, and how far they run
# past the dimension line, in paper mm (ymdraw's DIM.gap and DIM.beyond), for older drawings.
DIM_GAP_MM, DIM_BEYOND_MM = 1.0, 1.5
# mm in each of ymdraw's units, for a line dimension's /Measure.
MM_PER_UNIT = {"mm": 1.0, "m": 1000.0, "in": 25.4, "ft-in": 304.8}

Point = tuple[float, float]


class MarkupError(YmprintAuthoringError):
    """A drawing that can't be written as markup, with what to do."""


# --- reading the drawing ----------------------------------------------------------


def read_markup(svg_path: pathlib.Path) -> tuple[dict, dict]:
    """The drawing's root attributes and its markup (the JSON ymdraw saved)."""
    text = svg_path.read_text(encoding="utf-8")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise MarkupError(f"{svg_path.name} isn't an SVG ymprint can read: {exc}.") from exc
    attrs = dict(root.attrib)
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "metadata" and node.get("id") == MARKUP_ID:
            try:
                return attrs, json.loads(node.text or "")
            except ValueError as exc:
                raise MarkupError(f"The markup saved in {svg_path.name} can't be read ({exc}). Open the drawing and save it again.") from exc
    if attrs.get("data-ymdraw"):
        raise MarkupError(
            f"{svg_path.name} was saved by an older drawing editor, without what its markup export needs. "
            "Open it in the drawing editor (ymdraw 0.7 or later) and save it again."
        )
    raise MarkupError(f"{svg_path.name} isn't a drawing from the drawing editor, so it has no markup to export.")


def _view_box(attrs: dict, name: str) -> tuple[float, float, float, float]:
    try:
        x, y, w, h = (float(v) for v in attrs["viewBox"].replace(",", " ").split())
    except (KeyError, ValueError):
        raise MarkupError(f"{name} has no viewBox, so where its markup goes can't be worked out.")
    if w <= 0 or h <= 0:
        raise MarkupError(f"{name} has an empty viewBox.")
    return x, y, w, h


def _mm(value: str) -> Optional[float]:
    m = re.fullmatch(r"\s*([\d.]+)\s*mm\s*", value or "")
    return float(m.group(1)) if m else None


# --- the page ---------------------------------------------------------------------


class Placement:
    """Where the drawing's SVG coordinates are on the page: 'to' maps one to points, from the page's top-left as shown."""

    def __init__(self, doc: mu.Document, to: Callable[[float, float], Point], k: float):
        self.doc = doc
        self.page = doc[0]
        self.to = to
        # Points per SVG unit.
        self.k = k
        # A paper millimetre in points: 1 on a blank page; on a sheet, as the sheet is to the drawing.
        self.mm = PT_PER_MM * k / PT_PER_PX


def place(svg_path: pathlib.Path, attrs: dict, markup: dict) -> Placement:
    """A new one-page PDF for the drawing: its sheet, or a blank page."""
    name = svg_path.name
    vx, vy, vw, vh = _view_box(attrs, name)
    underlay = attrs.get("data-ymdraw-underlay")
    if underlay:
        from .pdf_underlay import UnderlayError, open_pdf

        try:
            spec = json.loads(html.unescape(underlay))
            pdf = (svg_path.parent / str(spec["pdf"])).resolve()
            page_no = int(spec["page"])
            x0, y0, x1, y1 = (float(v) for v in spec["view"])
        except (ValueError, KeyError, TypeError):
            raise MarkupError(f"{name} names a PDF under it, but not in a form ymprint reads. Open it in the drawing editor and choose the PDF again.")
        try:
            src = open_pdf(pdf)
        except UnderlayError as exc:
            raise MarkupError(f"{name} is drawn over {spec['pdf']!r}, which can't be used: {exc}.") from exc
        if not 1 <= page_no <= src.page_count:
            raise MarkupError(f"{name} is drawn over page {page_no} of {pdf.name}, which has pages 1 to {src.page_count}.")
        doc = mu.open()
        doc.insert_pdf(src, from_page=page_no - 1, to_page=page_no - 1)
        sx, sy = (x1 - x0) / vw, (y1 - y0) / vh
        return Placement(doc, lambda x, y: (x0 + (x - vx) * sx, y0 + (y - vy) * sy), (sx + sy) / 2)
    page = (attrs.get("data-ymdraw-page") or "").split()
    at = (attrs.get("data-ymdraw-page-at") or "").split()
    origin = markup.get("origin")
    doc = mu.open()
    if len(page) == 9 and len(at) == 2 and origin and attrs.get("data-ymdraw-clipped"):
        # On the drawing's page (a sheet size), where it sits in the page's content box.
        w_mm, h_mm, top, _right, _bottom, left = (float(v) for v in page[1:7])
        ax, ay = float(at[0]), float(at[1])
        ox, oy = float(origin[0]), float(origin[1])
        doc.new_page(width=w_mm * PT_PER_MM, height=h_mm * PT_PER_MM)
        return Placement(
            doc,
            lambda x, y: ((x + ox - ax) * PT_PER_PX + left * PT_PER_MM, (y + oy - ay) * PT_PER_PX + top * PT_PER_MM),
            PT_PER_PX,
        )
    w_mm, h_mm = _mm(attrs.get("width", "")), _mm(attrs.get("height", ""))
    doc.new_page(width=(w_mm * PT_PER_MM) if w_mm else vw * PT_PER_PX, height=(h_mm * PT_PER_MM) if h_mm else vh * PT_PER_PX)
    return Placement(doc, lambda x, y: ((x - vx) * PT_PER_PX, (y - vy) * PT_PER_PX), PT_PER_PX)


# --- appearances ------------------------------------------------------------------


def _rgb(color: Optional[str]) -> Optional[tuple[float, float, float]]:
    """'#rrggbb' (or '#rgb', with or without alpha) as 0-1 floats; None for none or transparent."""
    if not color or color == "transparent":
        return None
    c = color.lstrip("#")
    if len(c) in (3, 4):
        c = "".join(ch * 2 for ch in c)
    if len(c) == 8:
        if c[6:] == "00":
            return None
        c = c[:6]
    try:
        return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (0, 0, 0)


def _n(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class Pen:
    """Writes an annotation's appearance stream in its form space (PDF space through the inverse of the form's /Matrix)."""

    def __init__(self, page: mu.Page, form: mu.Matrix):
        # Page points (top-left, as shown) to the unrotated page, to PDF space (bottom-left), then into the form.
        self.m = page.derotation_matrix * ~page.transformation_matrix * ~form
        self.ops: list[str] = []
        # What's drawn, in form space, so the form's box can be made to hold it.
        self.box = mu.EMPTY_RECT()
        self.pad = 0.0

    def xy(self, p: Point) -> str:
        q = mu.Point(p) * self.m
        self.box |= q
        return f"{_n(q.x)} {_n(q.y)}"

    def stroke_style(self, color, width: float, dash: Optional[Iterable[float]]):
        rgb = _rgb(color) or (0, 0, 0)
        self.pad = max(self.pad, width)
        self.ops.append(f"{_n(rgb[0])} {_n(rgb[1])} {_n(rgb[2])} RG {_n(width)} w 2 J 0 j 10 M")
        self.ops.append(f"[{' '.join(_n(d) for d in dash)}] 0 d" if dash else "[] 0 d")

    def head(self, arrow: list[Point]):
        """An open arrowhead (tip, then its barbs' ends): the two barbs, solid, bevelled at the tip so it stays sharp and doesn't overshoot."""
        tip, b1, b2 = arrow[:3]
        self.ops.append("[] 0 d 2 j")
        self.path([b1, tip, b2], False, "S")

    def text(self, text: str, size: float, color, center: Point, angle_deg: float):
        """One line of Helvetica (/Helv), centred on 'center' (shown points), turned 'angle_deg' clockwise as shown."""
        a = math.radians(angle_deg)
        tw = mu.get_text_length(text, fontname="helv", fontsize=size)
        r = (math.cos(a), math.sin(a))  # along the text, as shown (y down)
        down = (-r[1], r[0])
        o = (center[0] - r[0] * tw / 2 + down[0] * size * 0.36, center[1] - r[1] * tw / 2 + down[1] * size * 0.36)
        q0, q1 = mu.Point(o) * self.m, mu.Point(o[0] + r[0], o[1] + r[1]) * self.m
        ux, uy = q1.x - q0.x, q1.y - q0.y
        n = math.hypot(ux, uy) or 1.0
        ux, uy = ux / n, uy / n
        for corner in ((0, 0), (tw, 0), (tw, -size), (0, -size)):  # so the box holds the text
            self.xy((o[0] + r[0] * corner[0] + down[0] * corner[1], o[1] + r[1] * corner[0] + down[1] * corner[1]))
        rgb = _rgb(color) or (0, 0, 0)
        safe = text.encode("cp1252", "replace").decode("cp1252").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(
            f"BT /Helv {_n(size)} Tf {_n(rgb[0])} {_n(rgb[1])} {_n(rgb[2])} rg "
            f"{_n(ux)} {_n(uy)} {_n(-uy)} {_n(ux)} {_n(q0.x)} {_n(q0.y)} Tm ({safe}) Tj ET"
        )

    def fill_color(self, color) -> bool:
        rgb = _rgb(color)
        if rgb is None:
            return False
        self.ops.append(f"{_n(rgb[0])} {_n(rgb[1])} {_n(rgb[2])} rg")
        return True

    def path(self, pts: list[Point], closed: bool, op: str):
        self.ops.append(f"{self.xy(pts[0])} m " + " ".join(f"{self.xy(p)} l" for p in pts[1:]) + (" h" if closed else "") + f" {op}")

    def curve(self, segments: list[tuple[Point, Point, Point, Point]], op: str):
        """Closed cubic Béziers: (start, control, control, end) each."""
        out = [f"{self.xy(segments[0][0])} m"]
        out += [f"{self.xy(a)} {self.xy(b)} {self.xy(c)} c" for _, a, b, c in segments]
        self.ops.append(" ".join(out) + f" h {op}")

    def stream(self) -> str:
        return "\n".join(self.ops) + "\n"


def _ap_xref(doc: mu.Document, xref: int) -> int:
    kind, value = doc.xref_get_key(xref, "AP/N")
    if kind != "xref":
        raise MarkupError("An annotation was made without an appearance; the PDF library may be too old.")
    return int(value.split()[0])


def _form_matrix(doc: mu.Document, ap: int) -> mu.Matrix:
    kind, value = doc.xref_get_key(ap, "Matrix")
    if kind == "array":
        return mu.Matrix(*(float(v) for v in value.strip("[]").split()))
    return mu.Matrix(1, 0, 0, 1, 0, 0)


def _keep_opacity(old: str) -> str:
    """The graphics state that sets the annotation's opacity, from the library's stream."""
    m = re.search(r"/[A-Za-z0-9]+ gs", old)
    return m.group(0) + "\n" if m else ""


def _set_appearance(doc: mu.Document, xref: int, draw: Callable[[Pen], None], keep_text: bool = False, text_shift: float = 0.0):
    """
    Replaces annotation 'xref''s appearance with what 'draw' writes (a FreeText
    keeps its text, moved down by 'text_shift' points). Done on the saved file,
    opened again: the library draws an annotation it has changed afresh when it
    saves, over what was written here.
    """
    ap = _ap_xref(doc, xref)
    old = doc.xref_stream(ap).decode("latin-1")
    pen = Pen(doc[0], _form_matrix(doc, ap))
    draw(pen)
    body = _keep_opacity(old) + pen.stream()
    if keep_text:
        body += _text_part(old, text_shift)
    doc.update_stream(ap, body.encode("latin-1"))
    if any(op.startswith("BT /Helv") for op in pen.ops):
        doc.xref_set_key(ap, "Resources", "<</Font <</Helv <</Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding>>>>>>")
    _hold(doc, xref, ap, pen)


def _hold(doc: mu.Document, xref: int, ap: int, pen: Pen):
    """Grows the form's /BBox (and the annotation's /Rect) to hold all that's drawn, so none of it is clipped."""
    if pen.box.is_empty:
        return
    kind, value = doc.xref_get_key(ap, "BBox")
    if kind != "array":
        return
    box = mu.Rect(*(float(v) for v in value.strip("[]").split()))
    need = mu.Rect(pen.box.x0 - pen.pad, pen.box.y0 - pen.pad, pen.box.x1 + pen.pad, pen.box.y1 + pen.pad)
    if box.contains(need):
        return
    grown = box | need
    doc.xref_set_key(ap, "BBox", f"[{_n(grown.x0)} {_n(grown.y0)} {_n(grown.x1)} {_n(grown.y1)}]")
    kind, value = doc.xref_get_key(ap, "Matrix")
    if kind != "array" or value.split() in (["[1", "0", "0", "1", "0", "0]"], ["[1.0", "0.0", "0.0", "1.0", "0.0", "0.0]"]):
        r = mu.Rect(*(float(v) for v in doc.xref_get_key(xref, "Rect")[1].strip("[]").split())) | grown
        doc.xref_set_key(xref, "Rect", f"[{_n(r.x0)} {_n(r.y0)} {_n(r.x1)} {_n(r.y1)}]")


def _text_part(old: str, shift: float) -> str:
    """A FreeText's text (its clip, and the text drawn in it), without the library's border and callout line."""
    clip = old.rfind("\nW\nn\n")
    start = old.rfind("\n", 0, clip) + 1 if clip >= 0 else old.find("q\n")
    part = old[max(start, 0):]
    if shift:
        # The first translation is the text's top-left; down by 'shift'.
        part = re.sub(r"(1 0 -?0 1 [-\d.]+ )([-\d.]+)( cm)", lambda m: f"{m.group(1)}{_n(float(m.group(2)) - shift)}{m.group(3)}", part, count=1)
    return part


# --- the annotations --------------------------------------------------------------


def _label(annot: mu.Annot, item: dict, subject: str, contents: str = ""):
    annot.set_info(title=AUTHOR, subject=subject, content=contents)
    if item.get("id"):
        annot.parent.parent.xref_set_key(annot.xref, "NM", mu.get_pdf_str(str(item["id"])))


def _common(annot: mu.Annot, item: dict, width: float, dashes=None, fill=None):
    rgb = _rgb(item.get("color")) or (0, 0, 0)
    colors = {"stroke": rgb}
    if fill is not None:
        colors["fill"] = fill
    annot.set_colors(**colors)
    annot.set_border(width=width, dashes=[max(1, round(d)) for d in dashes] if dashes else None)
    opacity = float(item.get("opacity", 1))
    if opacity < 1:
        annot.set_opacity(opacity)
    annot.update()


def _ellipse_points(cx, cy, rx, ry, angle_deg, n=ELLIPSE_POINTS) -> list[Point]:
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return out


def _ellipse_curves(c: Point, rx: float, ry: float) -> list[tuple[Point, Point, Point, Point]]:
    cx, cy = c
    kx, ky = rx * KAPPA, ry * KAPPA
    e, s, w, n = (cx + rx, cy), (cx, cy + ry), (cx - rx, cy), (cx, cy - ry)
    return [
        (e, (cx + rx, cy + ky), (cx + kx, cy + ry), s),
        (s, (cx - kx, cy + ry), (cx - rx, cy + ky), w),
        (w, (cx - rx, cy - ky), (cx - kx, cy - ry), n),
        (n, (cx + kx, cy - ry), (cx + rx, cy - ky), e),
    ]


def _arrowhead(tip: Point, toward: Point, length: float, width: float) -> list[Point]:
    """An arrowhead at 'tip', pointing away from 'toward': the tip, then its barbs' ends."""
    dx, dy = tip[0] - toward[0], tip[1] - toward[1]
    d = math.hypot(dx, dy) or 1.0
    ux, uy = dx / d, dy / d
    bx, by = tip[0] - ux * length, tip[1] - uy * length
    return [tip, (bx - uy * width / 2, by + ux * width / 2), (bx + uy * width / 2, by - ux * width / 2)]


class Writer:
    def __init__(self, placement: Placement, attrs: Optional[dict] = None):
        self.p = placement
        self.attrs = attrs or {}
        self.doc = placement.doc
        self.page = placement.page
        # Shown page points to the unrotated page, where annotations are made.
        self.unrot = self.page.derotation_matrix
        self.count = 0
        # Each annotation's appearance, written once the file is saved: (xref, draw, keep_text, text_shift).
        self.appearances: list[tuple[int, Callable[[Pen], None], bool, float]] = []

    def appear(self, annot: mu.Annot, draw: Callable[[Pen], None], keep_text: bool = False, text_shift: float = 0.0):
        self.appearances.append((annot.xref, draw, keep_text, text_shift))

    def pt(self, xy) -> Point:
        return self.p.to(float(xy[0]), float(xy[1]))

    def raw(self, p: Point) -> mu.Point:
        return mu.Point(p) * self.unrot

    def width(self, item: dict) -> float:
        return max(0.05, float(item.get("width", 0.25)) * self.p.mm)

    def dash(self, item: dict):
        d = item.get("dash")
        return [float(v) * self.p.mm for v in d] if d else None

    def stroked(self, item: dict, subject: str, annot: mu.Annot, draw: Callable[[Pen], None], contents: str = ""):
        fill = _rgb(item.get("fill"))
        _common(annot, item, self.width(item), self.dash(item), fill)
        _label(annot, item, subject, contents)
        self.appear(annot, draw)
        self.count += 1

    # Shapes

    def line(self, item: dict):
        pts = [self.pt(p) for p in item["points"]]
        if len(pts) < 2:
            return
        closed = bool(item.get("closed")) and len(pts) > 2
        heads = item.get("arrows") or [False, False]
        w, dash, fill = self.width(item), self.dash(item), item.get("fill")
        if closed:
            annot = self.page.add_polygon_annot([self.raw(p) for p in pts])
        elif len(pts) == 2:
            annot = self.page.add_line_annot(self.raw(pts[0]), self.raw(pts[1]))
        else:
            annot = self.page.add_polyline_annot([self.raw(p) for p in pts])
        ends = [mu.PDF_ANNOT_LE_OPEN_ARROW if h else mu.PDF_ANNOT_LE_NONE for h in heads] if not closed and any(heads) else None
        if ends and len(pts) == 2:
            annot.set_line_ends(*ends)
        size = max(6 * w, 2.5 * self.p.mm)
        spread = size * HEAD_SPREAD

        def draw(pen: Pen):
            pen.stroke_style(item.get("color"), w, dash)
            filled = closed and pen.fill_color(fill)
            pen.path(pts, closed, "B" if filled else "S")
            if not closed and any(heads):
                if heads[0]:
                    pen.head(_arrowhead(pts[0], pts[1], size, spread))
                if heads[-1]:
                    pen.head(_arrowhead(pts[-1], pts[-2], size, spread))

        self.stroked(item, "line" if not closed else "polygon", annot, draw)
        if ends and len(pts) > 2:
            # Set straight into the dictionary: the library's set_line_ends tries to grow a PolyLine's
            # rectangle, and says it can't; the appearance's box is grown to fit instead (_hold).
            names = {mu.PDF_ANNOT_LE_NONE: "/None", mu.PDF_ANNOT_LE_OPEN_ARROW: "/OpenArrow"}
            self.doc.xref_set_key(annot.xref, "LE", f"[{names[ends[0]]} {names[ends[1]]}]")

    def rect(self, item: dict):
        x, y, w_, h_ = (float(item[k]) for k in ("x", "y", "w", "h"))
        angle = float(item.get("angle", 0))
        corners = [(x, y), (x + w_, y), (x + w_, y + h_), (x, y + h_)]
        if abs(angle % 360) > 1e-6 and abs(angle % 360 - 360) > 1e-6:
            cx, cy = x + w_ / 2, y + h_ / 2
            a = math.radians(angle)
            corners = [(cx + (px - cx) * math.cos(a) - (py - cy) * math.sin(a), cy + (px - cx) * math.sin(a) + (py - cy) * math.cos(a)) for px, py in corners]
            pts = [self.pt(c) for c in corners]
            annot = self.page.add_polygon_annot([self.raw(p) for p in pts])
        else:
            pts = [self.pt(c) for c in corners]
            annot = self.page.add_rect_annot(mu.Rect(self.raw(pts[0]), self.raw(pts[2])).normalize())
        w, dash, fill = self.width(item), self.dash(item), item.get("fill")

        def draw(pen: Pen):
            pen.stroke_style(item.get("color"), w, dash)
            pen.path(pts, True, "B" if pen.fill_color(fill) else "S")

        self.stroked(item, "rectangle", annot, draw)

    def polygon(self, item: dict):
        self.line({**item, "closed": True, "arrows": [False, False]})

    def ellipse(self, item: dict):
        cx, cy, rx, ry = (float(item[k]) for k in ("cx", "cy", "rx", "ry"))
        angle = float(item.get("angle", 0))
        w, dash, fill = self.width(item), self.dash(item), item.get("fill")
        if abs(angle % 180) > 1e-6 and abs(angle % 180 - 180) > 1e-6:
            pts = [self.pt(p) for p in _ellipse_points(cx, cy, rx, ry, angle)]
            annot = self.page.add_polygon_annot([self.raw(p) for p in pts])

            def draw(pen: Pen):
                pen.stroke_style(item.get("color"), w, dash)
                pen.path(pts, True, "B" if pen.fill_color(fill) else "S")
        else:
            a, b = self.pt((cx - rx, cy - ry)), self.pt((cx + rx, cy + ry))
            annot = self.page.add_circle_annot(mu.Rect(self.raw(a), self.raw(b)).normalize())
            c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

            def draw(pen: Pen):
                pen.stroke_style(item.get("color"), w, dash)
                pen.curve(_ellipse_curves(c, abs(b[0] - a[0]) / 2, abs(b[1] - a[1]) / 2), "B" if pen.fill_color(fill) else "S")

        self.stroked(item, "ellipse", annot, draw)

    def ink(self, item: dict):
        pts = [self.pt(p) for p in item["points"]]
        if len(pts) < 2:
            return
        annot = self.page.add_ink_annot([[tuple(self.raw(p)) for p in pts]])
        w = self.width(item)

        def draw(pen: Pen):
            pen.stroke_style(item.get("color"), w, None)
            pen.ops[-2] = pen.ops[-2].replace("2 J 0 j", "1 J 1 j")  # a pen line: round, as drawn
            pen.path(pts, False, "S")

        self.stroked({**item, "fill": None, "dash": None}, "freehand", annot, draw)

    # Notes

    def _freetext(self, note: dict, rect_pts: tuple[Point, Point], *, align: str, border: float, callout=None, frame: str = "none",
                  item: Optional[dict] = None, subject: str = "text"):
        """A FreeText for 'note' in the rectangle given (shown points), with what's round it drawn by 'frame'."""
        size = max(1.0, float(note.get("size", 20)) * self.p.k)
        (x0, y0), (x1, y1) = rect_pts
        # A little room, so the text doesn't wrap where the drawing's didn't.
        grow = 0.03 * (x1 - x0) + 1.0
        if frame == "none":
            x0, x1 = (x0 - grow, x1 + grow) if align == "center" else (x0 - 2 * grow, x1) if align == "right" else (x0, x1 + 2 * grow)
        rect = mu.Rect(self.raw((x0, y0)), self.raw((x1, y1))).normalize()
        text = str(note.get("text", ""))
        rgb = _rgb(note.get("color")) or (0, 0, 0)
        rotate = (-round(float(note.get("angle", 0)) / 90) * 90 + self.page.rotation) % 360
        kwargs = dict(fontsize=size, fontname="Helv", text_color=rgb, border_width=border,
                      align={"left": mu.TEXT_ALIGN_LEFT, "center": mu.TEXT_ALIGN_CENTER, "right": mu.TEXT_ALIGN_RIGHT}.get(align, 0),
                      rotate=rotate)
        if callout:
            kwargs.update(callout=[self.raw(p) for p in callout], line_end=mu.PDF_ANNOT_LE_OPEN_ARROW)
        annot = self.page.add_freetext_annot(rect, text, **kwargs)
        opacity = float(note.get("opacity", 1))
        if opacity < 1:
            annot.set_opacity(opacity)
            annot.update()
        _label(annot, item or note, subject, text)
        # The text, centred up and down in a frame (the library puts it at the top).
        lines = max(1, text.count("\n") + 1)
        shift = max(0.0, ((y1 - y0) - lines * size * 1.2) / 2 - border * 2) if frame != "none" else 0.0
        return annot, shift

    def text(self, item: dict):
        x, y, w, h = (float(item[k]) for k in ("x", "y", "w", "h"))
        a, b = self.pt((x, y)), self.pt((x + w, y + h))
        annot, shift = self._freetext(item, (a, b), align=item.get("align", "left"), border=0)
        self.appear(annot, lambda pen: None, keep_text=True, text_shift=shift)
        self.count += 1

    def leader(self, item: dict):
        note = item["note"]
        frame = item.get("frame", "none")
        line = [self.pt(p) for p in item["line"]]
        arrow = [self.pt(p) for p in item["arrow"]] if item.get("arrow") else None
        tip = arrow[0] if arrow else line[0]
        # The leg runs to the tip: it is the arrow's shaft (a drawing from before ymdraw 0.7 stops it at the arrowhead's base).
        line = [tip] + line[1:]
        if item.get("box"):
            bx, by, bw, bh = (float(v) for v in item["box"])
        else:
            bx, by, bw, bh = (float(note[k]) for k in ("x", "y", "w", "h"))
        a, b = self.pt((bx, by)), self.pt((bx + bw, by + bh))
        # The callout line: tip, knee, end (on the note); no knee when the leg meets the note's edge.
        knee, end = line[1], line[-1]
        callout = [tip, knee, end] if math.dist(knee, end) > 1e-6 else [tip, end]
        w, dash, fill = self.width(item), self.dash(item), item.get("fill")
        annot, shift = self._freetext(note, (a, b), align="center" if frame != "none" else note.get("align", "left"), border=w,
                                      callout=callout, frame=frame, item=item, subject="callout" if frame == "box" else "tag" if frame == "circle" else "leader")
        if frame == "none":
            # The note's own box (not the grown one), so the text's left edge stays put: no shift.
            shift = 0.0

        def draw(pen: Pen):
            pen.stroke_style(item.get("color"), w, dash)
            pen.path(line, False, "S")
            if frame == "box":
                pen.path([a, (b[0], a[1]), b, (a[0], b[1])], True, "B" if pen.fill_color(fill) else "S")
            elif frame == "circle":
                c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                pen.curve(_ellipse_curves(c, abs(b[0] - a[0]) / 2, abs(b[1] - a[1]) / 2), "B" if pen.fill_color(fill) else "S")
            if arrow:
                pen.head(arrow)

        self.appear(annot, draw, keep_text=True, text_shift=shift)
        self.count += 1

    def dimension(self, item: dict):
        """
        One Line annotation, a line dimension (/IT /LineDimension): /L between the points
        measured, the dimension line /LL from it, with extension lines (/LLO gap, /LLE past
        it), open arrows at both ends (/LE), and the value as its caption (/Cap, /CP /Top,
        /CO, /Contents); /Measure says how lengths are worked out at the drawing's scale.
        """
        note = item["note"]
        text = str(note.get("text", ""))
        w, dash = self.width(item), self.dash(item)
        t0, t1 = (self.pt(v) for v in item["line"])
        exts = [[self.pt(v) for v in e] for e in item.get("ext", [])]
        arrows = [[self.pt(v) for v in a] for a in item.get("arrows", [])]
        m0, m1 = self._measured(item, exts, t0, t1)
        # In PDF space (unrotated, y up), where "top" and /LL's sign are worked out.
        to_pdf = self.page.derotation_matrix * ~self.page.transformation_matrix
        P = lambda q: mu.Point(q) * to_pdf
        size = max(1.0, float(note.get("size", 13)) * self.p.k)
        angle = float(note.get("angle", 0))
        a = math.radians(angle)
        c_shown = self.pt((float(note["x"]) + float(note["w"]) / 2, float(note["y"]) + float(note["h"]) / 2))
        up = P((c_shown[0] + math.sin(a), c_shown[1] - math.cos(a))) - P(c_shown)
        # The line runs so its left side (the caption's "top") is the side the value is read up from.
        d = P(t1) - P(t0)
        if -d.y * up.x + d.x * up.y < 0:
            t0, t1, m0, m1 = t1, t0, m1, m0
            d = P(t1) - P(t0)
        L = abs(d)
        if L < 1e-6:
            return
        u = d / L
        nl = mu.Point(-u.y, u.x)
        dot = lambda v, q: v.x * q.x + v.y * q.y
        # Each point measured's distance to the dimension line, along the left normal; /L goes
        # through the nearer one (one extension line, of a linear dimension between points at
        # different heights, then starts short of what it measures by the difference).
        offs = [dot(P(t) - P(m), nl) for t, m in ((t0, m0), (t1, m1))]
        ll = min(offs, key=abs)
        l0, l1 = P(t0) - nl * ll, P(t1) - nl * ll
        # /LLO is the gap before the leader lines start, and /LL their length up to the dimension
        # line (so it is /LLO + /LL from /L), as MuPDF reads them; /LLE runs on past it.
        gap = min(DIM_GAP_MM * self.p.mm, abs(ll))
        lle = abs(dot(P(exts[0][1]) - P(t0), nl)) if exts else DIM_BEYOND_MM * self.p.mm
        to_raw = self.page.transformation_matrix  # PDF space to the unrotated page (it is its own inverse)
        annot = self.page.add_line_annot(l0 * to_raw, l1 * to_raw)
        annot.set_line_ends(mu.PDF_ANNOT_LE_OPEN_ARROW, mu.PDF_ANNOT_LE_OPEN_ARROW)
        x = annot.xref
        mid = (P(t0) + P(t1)) / 2
        c = P(c_shown)
        h = float(note["h"]) * self.p.k
        caption_offset = (dot(c - mid, u), dot(c - mid, nl) - h / 2)
        for key, value in [
            ("IT", "/LineDimension"), ("LL", _n(math.copysign(abs(ll) - gap, ll))), ("LLE", _n(lle)), ("LLO", _n(gap)),
            ("Cap", "true"), ("CP", "/Top"), ("CO", f"[{_n(caption_offset[0])} {_n(caption_offset[1])}]"),
        ]:
            self.doc.xref_set_key(x, key, value)
        measure = self._measure()
        if measure:
            self.doc.xref_set_key(x, "Measure", measure)

        def draw(pen: Pen):
            pen.stroke_style(item.get("color"), w, dash)
            for e in exts:
                pen.path(e, False, "S")
            pen.path([t0, t1], False, "S")
            for h_ in arrows:
                pen.head(h_)
            pen.text(text, size, note.get("color") or item.get("color"), c_shown, angle)

        self.stroked(item, "dimension", annot, draw, contents=text)

    def _measured(self, item: dict, exts, t0: Point, t1: Point) -> tuple[Point, Point]:
        """The points a dimension measures (shown points): saved by ymdraw, or, from an older drawing, back along each extension line by the gap."""
        if item.get("measured"):
            return tuple(self.pt(v) for v in item["measured"])  # type: ignore[return-value]
        out = []
        for e, t in zip(exts, (t0, t1)):
            dx, dy = e[0][0] - e[1][0], e[0][1] - e[1][1]
            n = math.hypot(dx, dy) or 1.0
            g = DIM_GAP_MM * self.p.mm
            out.append((e[0][0] + dx / n * g, e[0][1] + dy / n * g))
        return (out[0], out[1]) if len(out) == 2 else (t0, t1)

    def _measure(self) -> Optional[str]:
        """
        A /Measure (rectilinear) for the drawing's scale, so a markup tool works out a
        dimension's length again if it's moved: from points (PDF space) to the drawing's
        unit. None when the drawing has no scale.
        """
        ratio = re.fullmatch(r"\s*([\d.]+)\s*[:/]\s*([\d.]+)\s*", self.attrs.get("data-ymdraw-scale", "") or "")
        unit = self.attrs.get("data-ymdraw-unit", "")
        if not ratio or unit not in MM_PER_UNIT:
            return None
        paper, world = float(ratio.group(1)), float(ratio.group(2))
        if paper <= 0 or world <= 0:
            return None
        try:
            precision = int(float(self.attrs.get("data-ymdraw-precision", "0")))
        except ValueError:
            precision = 0
        # World mm in one point: a point is 1/k SVG units (scene px), each MM_PER_PX paper mm, at the scale.
        mm_per_pt = MM_PER_PX / self.p.k * world / paper
        label = f"{_n(paper)}:{_n(world)}"
        if unit == "ft-in":
            den = 2 ** max(0, min(8, precision))
            x = (f"[<</Type /NumberFormat /U (') /C {mm_per_pt / 304.8:.8g} /F /T /D 1 /PS ()>> "
                 f"<</Type /NumberFormat /U (\") /C 12 /F /F /D {den} /PS ()>>]")
            area = f"[<</Type /NumberFormat /U (sq ft) /C 1 /D 100>>]"
        else:
            den = 10 ** max(0, min(6, precision))
            x = f"[<</Type /NumberFormat /U ({unit}) /C {mm_per_pt / MM_PER_UNIT[unit]:.8g} /F /D /D {den}>>]"
            area = f"[<</Type /NumberFormat /U (sq {unit}) /C 1 /D {den}>>]"
        return f"<</Type /Measure /Subtype /RL /R ({label}) /X {x} /D {x} /A {area}>>"


def export_markup(svg_path: str | pathlib.Path, out_path: str | pathlib.Path) -> pathlib.Path:
    """Writes the drawing at 'svg_path' as one PDF page of annotations to 'out_path'; returns it."""
    svg_path, out_path = pathlib.Path(svg_path), pathlib.Path(out_path)
    attrs, markup = read_markup(svg_path)
    if not isinstance(markup, dict) or markup.get("version") != 1 or not isinstance(markup.get("items"), list):
        raise MarkupError(f"The markup saved in {svg_path.name} is from a newer drawing editor than this ymprint reads. Update ymprint.")
    placement = place(svg_path, attrs, markup)
    writer = Writer(placement, attrs)
    for item in markup["items"]:
        kind = item.get("type") if isinstance(item, dict) else None
        handler = getattr(writer, kind, None) if kind in ("line", "rect", "polygon", "ellipse", "ink", "text", "leader", "dimension") else None
        if handler is not None:
            handler(item)
    placement.doc.set_metadata({"title": svg_path.stem, "creator": "ymprint", "producer": "ymprint (PyMuPDF)"})
    # The appearances go on the saved file, opened again (see _set_appearance).
    doc = mu.open("pdf", placement.doc.tobytes())
    for xref, draw, keep_text, shift in writer.appearances:
        _set_appearance(doc, xref, draw, keep_text, shift)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path, garbage=3, deflate=True)
    return out_path
