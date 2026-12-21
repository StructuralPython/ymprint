"""A drawing's markup as a PDF page of annotations (`_drawing` with `export`, in `ym build`)."""
import html
import json
import pathlib
from types import SimpleNamespace

import pymupdf as mu
import pytest

from ymprint import report_reader  # noqa: F401  (registers blocks)
from ymprint.blocks import convert_blocks
from ymprint.config.config_loaders import load_report_config
from ymprint.context_builder import build_context
from ymprint.drawing_markup import MarkupError, export_markup
from ymprint.errors import BlockError

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

# SVG units are scene pixels: 0.75 pt each. The viewBox starts at (10, 20).
ITEMS = [
    {"type": "rect", "id": "r1", "x": 10, "y": 20, "w": 200, "h": 100, "angle": 0, "color": "#1e1e1e", "fill": "#ffc9c9", "width": 0.35, "dash": None, "opacity": 1},
    {"type": "rect", "id": "r2", "x": 300, "y": 20, "w": 40, "h": 40, "angle": 30, "color": "#1e1e1e", "fill": None, "width": 0.35, "dash": None, "opacity": 1},
    {"type": "ellipse", "id": "e1", "cx": 400, "cy": 200, "rx": 40, "ry": 40, "angle": 0, "color": "#e03131", "fill": None, "width": 0.5, "dash": [12, 2, 2, 2], "opacity": 0.5},
    {"type": "line", "id": "l1", "points": [[10, 300], [410, 300]], "closed": False, "arrows": [False, False], "color": "#1e1e1e", "fill": None, "width": 0.35, "dash": [3, 1.5], "opacity": 1},
    {"type": "line", "id": "l2", "points": [[10, 340], [100, 340], [100, 400]], "closed": False, "arrows": [False, True], "color": "#1e1e1e", "fill": None, "width": 0.35, "dash": None, "opacity": 1},
    {"type": "polygon", "id": "p1", "points": [[500, 20], [540, 60], [500, 100], [460, 60]], "color": "#1e1e1e", "fill": None, "width": 0.35, "dash": None, "opacity": 1},
    {"type": "ink", "id": "i1", "points": [[500, 300], [510, 305], [520, 300]], "color": "#1e1e1e", "fill": None, "width": 0.5, "dash": None, "opacity": 1},
    {"type": "text", "text": "GRID A", "x": 20, "y": 420, "w": 68, "h": 23, "size": 20, "align": "left", "angle": 0, "color": "#1e1e1e", "opacity": 1},
    {"type": "leader", "id": "n1", "frame": "box", "line": [[218, 30], [330, -30], [345, -30]], "arrow": [[210, 20], [218, 24], [214, 28]],
     "box": [345, -42, 96, 24], "note": {"text": "SEE DETAIL 4", "x": 349, "y": -40, "w": 88, "h": 20, "size": 14, "align": "center", "angle": 0, "color": "#1e1e1e", "opacity": 1},
     "color": "#1e1e1e", "fill": "#ffffff", "width": 0.265, "dash": None, "opacity": 1},
    {"type": "dimension", "id": "d1", "ext": [[[10, 130], [10, 170]], [[210, 130], [210, 170]]], "line": [[10, 160], [210, 160]],
     "arrows": [[[10, 160], [19, 158], [19, 162]], [[210, 160], [201, 158], [201, 162]]],
     "note": {"text": "5.00", "x": 95, "y": 138, "w": 30, "h": 18, "size": 14, "align": "center", "angle": 0, "color": "#1e1e1e", "opacity": 1},
     "color": "#1e1e1e", "fill": None, "width": 0.265, "dash": None, "opacity": 1},
]


def _svg(tmp_path, items=ITEMS, attrs="", name="plan.svg", markup=True):
    meta = html.escape(json.dumps({"version": 1, "origin": [0, 0], "items": items}), quote=False)
    path = tmp_path / name
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="158.75mm" height="132.292mm" viewBox="10 -50 600 500" data-ymdraw="1" {attrs}>'
        '<rect x="10" y="20" width="200" height="100"/>'
        + (f'<metadata id="ymdraw-markup">{meta}</metadata>' if markup else "")
        + "</svg>",
        encoding="utf-8",
    )
    return path


_KEEP = []  # pages stay alive while their annotations are used


def _annots(pdf):
    doc = mu.open(pdf)
    page = doc[0]
    _KEEP.append(page)
    annots = list(page.annots())
    return doc, {a.info["subject"]: a for a in annots}, annots


def _ap(doc, annot):
    return doc.xref_stream(int(doc.xref_get_key(annot.xref, "AP/N")[1].split()[0])).decode("latin-1")


def test_everything_drawn_becomes_an_annotation(tmp_path):
    out = export_markup(_svg(tmp_path), tmp_path / "out" / "plan-markup.pdf")
    doc, by_subject, annots = _annots(out)
    page = _KEEP[-1]
    # A blank page the drawing's size.
    assert page.rect.width == pytest.approx(600 * 0.75, abs=0.1) and page.rect.height == pytest.approx(500 * 0.75, abs=0.1)
    assert [a.type[1] for a in annots] == [
        "Square", "Polygon", "Circle", "Line", "PolyLine", "Polygon", "Ink", "FreeText", "FreeText", "Line", "Line", "Line", "FreeText",
    ]
    rect = annots[0]
    # Where the drawing put it: (10, 20) is the viewBox's corner + (0, 70) units.
    assert rect.rect.x0 == pytest.approx(0, abs=1) and rect.rect.y0 == pytest.approx(70 * 0.75, abs=1)
    assert rect.info["title"] == "ymdraw"
    assert doc.xref_get_key(rect.xref, "NM") == ("string", "r1")
    assert annots[2].opacity == pytest.approx(0.5)
    assert annots[4].line_ends == (mu.PDF_ANNOT_LE_NONE, mu.PDF_ANNOT_LE_OPEN_ARROW)


def test_appearances_have_square_ends_linetypes_and_open_arrowheads(tmp_path):
    doc, by_subject, annots = _annots(export_markup(_svg(tmp_path), tmp_path / "m.pdf"))
    for a in annots:
        if a.type[1] in ("Square", "Line", "PolyLine", "Polygon", "Circle"):
            assert " 2 J 0 j" in _ap(doc, a), a.type
    assert "1 J 1 j" in _ap(doc, by_subject["freehand"])  # a pen stays round
    # Center linetype: 12 2 2 2 paper mm, in points; Hidden on the line.
    assert "[34.016 5.669 5.669 5.669] 0 d" in _ap(doc, by_subject["ellipse"])
    assert "[8.504 4.252] 0 d" in _ap(doc, annots[3])
    # Filled rectangle: fill and stroke.
    assert " rg" in _ap(doc, annots[0]) and _ap(doc, annots[0]).rstrip().endswith("B")
    # The dimension's arrowheads are open: two barbs each, stroked through the tip, nothing filled.
    dim = by_subject["dimension"]
    ap = _ap(doc, dim)
    assert ap.count("[] 0 d 2 j") == 2 and " rg" not in ap and " b\n" not in ap and " f\n" not in ap
    pen_paths = [l for l in ap.splitlines() if l.endswith(" S")]
    assert len(pen_paths) == 3 and all(l.count(" l") == 2 for l in pen_paths[1:])  # line, then barb-tip-barb twice
    assert doc.xref_get_key(dim.xref, "IT") == ("name", "/LineDimension")
    assert dim.info["content"] == "5.00"
    assert dim.line_ends == (mu.PDF_ANNOT_LE_OPEN_ARROW, mu.PDF_ANNOT_LE_OPEN_ARROW)
    # An arrow line's head is open too.
    assert " rg" not in _ap(doc, annots[4]) and "[] 0 d 2 j" in _ap(doc, annots[4])


def test_a_callout_is_freetext_with_its_callout_line_box_and_text(tmp_path):
    doc, by_subject, _ = _annots(export_markup(_svg(tmp_path), tmp_path / "m.pdf"))
    c = by_subject["callout"]
    assert c.type[1] == "FreeText" and c.info["content"] == "SEE DETAIL 4"
    kind, cl = doc.xref_get_key(c.xref, "CL")
    assert kind == "array" and len(cl.strip("[]").split()) == 6  # tip, knee, end
    ap = _ap(doc, c)
    assert "(SEE DETAIL 4) Tj" in ap and ap.count("[] 0 d 2 j") == 1  # its text, and one open arrowhead
    assert c.line_ends[1] == mu.PDF_ANNOT_LE_OPEN_ARROW or doc.xref_get_key(c.xref, "LE")[1] == "/OpenArrow"
    # The callout line runs to the tip (210, 20), the arrowhead's point, not the base the item's line starts at.
    # On the page: ((210 - 10) * 0.75, (20 + 50) * 0.75) = (150, 52.5); PDF space is y up from 375.
    leg = next(l for l in ap.splitlines() if l.endswith(" S"))
    x, y = (float(v) for v in leg.split()[:2])
    assert (x, y) == pytest.approx((150, 375 - 52.5), abs=0.01)
    assert "1 1 1 rg" in ap  # the box's white fill
    assert "GRID A" in _ap(doc, by_subject["text"])
    words = {w for a in _KEEP[-1].annots() for w in (a.info["content"] or "").split()}
    assert {"SEE", "DETAIL", "4", "5.00", "GRID", "A"} <= words


@pytest.mark.parametrize("rotation", [0, 90])
def test_over_a_sheet_the_page_is_the_sheet_and_markup_lands_on_its_view(tmp_path, rotation):
    src = mu.open()
    page = src.new_page(width=842, height=595)
    page.set_rotation(rotation)
    page.insert_text((700, 500), "TITLE BLOCK")  # unrotated page coordinates
    src.save(tmp_path / "sheet.pdf")
    shown = page.rect
    spec = {"pdf": "sheet.pdf", "page": 1, "size": [shown.width, shown.height], "view": [100, 100, 100 + 600 * 0.75, 100 + 500 * 0.75]}
    svg = _svg(tmp_path, attrs=f'data-ymdraw-underlay="{html.escape(json.dumps(spec), quote=True)}"')
    doc, by_subject, annots = _annots(export_markup(svg, tmp_path / "m.pdf"))
    p = _KEEP[-1]
    assert p.rotation == rotation and p.rect == shown
    assert "TITLE BLOCK" in p.get_text()  # the sheet itself, under the markup
    # The filled rectangle (10, 20)-(210, 120) on the page as shown: its outline dark, inside it pink.
    x0, y0 = 100 + (10 - 10) * 0.75, 100 + (20 + 50) * 0.75
    x1, y1 = x0 + 200 * 0.75, y0 + 100 * 0.75
    pix = p.get_pixmap(dpi=72)
    px = lambda x, y: pix.pixel(int(round(x)), int(round(y)))[:3]
    # An edge is dark within two pixels of where it should be (edges are anti-aliased).
    dark = lambda x, y: min(sum(px(int(x) + dx, int(y) + dy)) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)) < 400
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    assert all(dark(x, y) for x, y in [(xm, y0), (xm, y1), (x0 + 1, ym), (x1, ym)])
    assert not dark(xm, y0 - 6) and not dark(x0 - 6, ym)
    r_, g_, b_ = px(xm, ym)
    assert r_ > 240 and g_ < 220  # #ffc9c9


def test_on_its_page_a_drawing_goes_where_the_page_puts_it(tmp_path):
    # An A4 page, its content box at scene (400, 100); the SVG's (0, 0) is scene (300, 0).
    attrs = 'data-ymdraw-page="A4 210 297 20 20 20 25 165 257" data-ymdraw-page-at="400 100" data-ymdraw-clipped="1"'
    meta_items = [dict(ITEMS[0], x=150, y=150)]  # scene (450, 150): 50 px right and down of the content box's corner
    path = _svg(tmp_path, items=meta_items, attrs=attrs)
    text = path.read_text().replace('"origin": [0, 0]', '"origin": [300, 0]')
    path.write_text(text)
    doc, _, annots = _annots(export_markup(path, tmp_path / "m.pdf"))
    assert doc[0].rect.width == pytest.approx(210 * 72 / 25.4, abs=0.1)
    left, top = 25 * 72 / 25.4, 20 * 72 / 25.4
    assert annots[0].rect.x0 == pytest.approx(left + 50 * 0.75, abs=1)
    assert annots[0].rect.y0 == pytest.approx(top + 50 * 0.75, abs=1)


def test_a_drawing_saved_without_markup_says_to_save_it_again(tmp_path):
    with pytest.raises(MarkupError, match="save it again"):
        export_markup(_svg(tmp_path, markup=False), tmp_path / "m.pdf")


# --- the block ---------------------------------------------------------------------


@pytest.fixture
def ctx(tmp_path):
    styles, tbl, doc = load_report_config()
    c = build_context({}, styles, doc, tbl, {}, tmp_path / "report.yml", tmp_path / "report.pdf", None)
    c["base_dir"] = tmp_path
    return c


def _event(tmp_path, mode):
    return SimpleNamespace(mode=mode, config_paths=(), project_root=tmp_path, written=[], warnings=[])


def test_ym_build_writes_the_export_to_the_build_folder(tmp_path, ctx):
    _svg(tmp_path)
    ctx["render_event"] = event = _event(tmp_path, "build")
    convert_blocks("_drawing", {"source": "plan.svg", "export": "plan-markup.pdf"}, ctx)
    out = tmp_path / "build" / "plan-markup.pdf"
    assert out.is_file() and event.written == [out.resolve()]
    assert len(list(mu.open(out)[0].annots())) == 13


@pytest.mark.parametrize("mode", ["convert", "live"])
def test_convert_and_live_skip_the_export(tmp_path, ctx, mode):
    _svg(tmp_path)
    ctx["render_event"] = event = _event(tmp_path, mode)
    convert_blocks("_drawing", {"source": "plan.svg", "export": "plan-markup.pdf"}, ctx)
    assert not (tmp_path / "build").exists() and event.written == []


@pytest.mark.parametrize("name, says", [
    ("../out.pdf", "file name in the build folder"),
    ("/tmp/out.pdf", "file name in the build folder"),
    ("markup.png", "must name a PDF"),
])
def test_export_must_be_a_pdf_in_the_build_folder(tmp_path, ctx, name, says):
    _svg(tmp_path)
    ctx["render_event"] = _event(tmp_path, "build")
    with pytest.raises(BlockError, match=says):
        convert_blocks("_drawing", {"source": "plan.svg", "export": name}, ctx)


def test_an_old_drawing_in_a_build_is_an_error_that_says_what_to_do(tmp_path, ctx):
    _svg(tmp_path, markup=False)
    ctx["render_event"] = _event(tmp_path, "build")
    with pytest.raises(BlockError, match="drawing editor"):
        convert_blocks("_drawing", {"source": "plan.svg", "export": "plan-markup.pdf"}, ctx)
