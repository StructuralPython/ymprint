"""A PDF page under a drawing: its lines for snapping, its image, and printing it under the drawing."""
import json
import pathlib

import pymupdf as mu
import pytest

from ymprint import Ymprint
from ymprint.pdf_underlay import UnderlayError, clean_segments, page_underlay, pdf_pages

MM = 72 / 25.4


def _sheet(path: pathlib.Path, rotation: int = 0) -> pathlib.Path:
    """A 600 × 400 pt sheet: a box, a line drawn twice and in overlapping pieces, hatching, a curve, scale notes."""
    doc = mu.open()
    page = doc.new_page(width=600, height=400)
    shape = page.new_shape()
    shape.draw_rect(mu.Rect(100, 100, 300, 250))  # 4 edges
    shape.draw_line((100, 300), (400, 300))
    shape.draw_line((100, 300), (400, 300))  # again
    shape.draw_line((400, 320), (450, 320))  # in pieces that overlap and touch: one line 400–550
    shape.draw_line((440, 320), (500, 320))
    shape.draw_line((500, 320), (550, 320))
    for i in range(30):  # hatching
        shape.draw_line((320 + i * 3, 120), (321 + i * 3, 121))
    shape.draw_bezier((350, 200), (380, 150), (420, 150), (450, 200))
    shape.finish(color=(0, 0, 0), width=0.5, closePath=False)
    shape.commit()
    page.insert_text((110, 270), 'PLAN  1/4" = 1\'-0"', fontsize=8)
    page.insert_text((400, 380), "DETAIL 1:50", fontsize=8)
    if rotation:
        page.set_rotation(rotation)
    doc.save(path)
    return path


def test_pages_have_their_size_as_shown(tmp_path):
    info = pdf_pages(_sheet(tmp_path / "a.pdf"), thumb_px=50)
    assert info["pages"][0]["size"] == [600, 400]
    assert info["pages"][0]["thumb"].startswith("data:image/png;base64,")
    turned = pdf_pages(_sheet(tmp_path / "b.pdf", rotation=90))
    assert turned["pages"][0]["size"] == [400, 600] and turned["pages"][0]["rotation"] == 90


def test_lines_are_cleaned_for_snapping(tmp_path):
    u = page_underlay(_sheet(tmp_path / "a.pdf"), 1, image_px=300)
    lines = {tuple(l) for l in u["lines"]}
    assert lines == {
        (100, 100, 300, 100), (300, 100, 300, 250), (100, 250, 300, 250), (100, 100, 100, 250),
        (100, 300, 400, 300), (400, 320, 550, 320),
    }
    assert len(u["curves"]) == 1
    assert u["curves"][0][:2] == [350, 200] and u["curves"][0][-2:] == [450, 200]
    assert u["size"] == [600, 400]


def test_scale_notes_are_found_with_where_they_are(tmp_path):
    u = page_underlay(_sheet(tmp_path / "a.pdf"), 1, image_px=300)
    texts = [s["text"] for s in u["scales"]]
    assert texts == ['1/4" = 1\'-0"', "1:50"]
    x0, y0, x1, y1 = u["scales"][1]["box"]
    assert 390 < x0 < x1 and 360 < y0 < y1 < 390


def test_a_rotated_page_has_its_lines_as_shown(tmp_path):
    u = page_underlay(_sheet(tmp_path / "a.pdf", rotation=90), 1, image_px=300)
    assert u["size"] == [400, 600]
    # Turned a quarter clockwise: (x, y) on the page is at (400 - y, x) as shown.
    assert [300, 100, 300, 400] in u["lines"] or [100, 100, 100, 400] in u["lines"]
    xs = [v for l in u["lines"] for v in l[0::2]]
    assert max(xs) <= 400


def test_an_image_of_part_of_a_page(tmp_path):
    u = page_underlay(_sheet(tmp_path / "a.pdf"), 1, image_px=400, clip=[100, 100, 300, 200], lines=False)
    assert u["image"]["box"] == [100, 100, 300, 200]
    assert u["image"]["dpi"] == pytest.approx(144)
    assert "lines" not in u


def test_bad_requests_say_what_is_wrong(tmp_path):
    with pytest.raises(UnderlayError, match="no such PDF"):
        page_underlay(tmp_path / "missing.pdf", 1)
    with pytest.raises(UnderlayError, match="no page 3"):
        page_underlay(_sheet(tmp_path / "a.pdf"), 3)
    (tmp_path / "x.pdf").write_text("not a pdf")
    with pytest.raises(UnderlayError):
        pdf_pages(tmp_path / "x.pdf")


def test_clean_segments_keeps_the_longest_past_the_limit():
    segs = [(0, i * 10, 10 + i, i * 10) for i in range(20)]
    kept = clean_segments(segs, limit=5)
    assert len(kept) == 5 and min(l[2] for l in kept) == 25


# ---- Printing -----------------------------------------------------------------------

VIEW = [80, 80, 320, 260]  # around the box


def _drawing(tmp_path: pathlib.Path, pdf: str, view=VIEW, page=1) -> pathlib.Path:
    """A drawing over the sheet's view, as ymdraw saves one: the view at the sheet's size, with its picture of the sheet."""
    w, h = view[2] - view[0], view[3] - view[1]
    spec = json.dumps({"pdf": pdf, "page": page, "view": view}).replace('"', "&quot;")
    (tmp_path / "_drawings").mkdir(exist_ok=True)
    path = tmp_path / "_drawings" / "markup.svg"
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w / MM:.3f}mm" height="{h / MM:.3f}mm" viewBox="0 0 {w * 4 / 3} {h * 4 / 3}" '
        f'data-ymdraw="1" data-ymdraw-scale="1:48" data-ymdraw-unit="ft-in" data-ymdraw-underlay="{spec}">'
        f'<image data-ymdraw-underlay-image="1" x="0" y="0" width="{w * 4 / 3}" height="{h * 4 / 3}" '
        f'href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="/>'
        f'<line x1="10" y1="10" x2="200" y2="10" stroke="#ff0000" stroke-width="2"/></svg>',
        encoding="utf-8")
    return path


def _render(tmp_path, block=None):
    doc = tmp_path / "note.yml"
    doc.write_text("Markup:\n  - _drawing:\n      source: _drawings/markup.svg\n", encoding="utf-8")
    Ymprint().render(doc, tmp_path / "note.pdf")
    return mu.open(tmp_path / "note.pdf")


def test_the_sheet_prints_under_the_drawing_cropped_to_its_view(tmp_path):
    _sheet(tmp_path / "sheet.pdf")
    _drawing(tmp_path, "../sheet.pdf")
    out = _render(tmp_path)
    page = out[0]
    assert not page.get_images(), "the editor's picture of the sheet isn't printed"
    reds = [d for d in page.get_drawings() if d.get("color") and d["color"][0] > 0.9 and d["color"][1] < 0.1]
    assert reds, "the drawing's own line prints"
    blacks = [d for d in page.get_drawings() if d.get("color") == (0.0, 0.0, 0.0)]
    # The box (100..300 × 100..250 on the sheet) is 20 pt in from the view's corner, at the sheet's size.
    left = min(d["rect"].x0 for d in reds)  # the red line starts 10 px (7.5 pt) in
    corner = mu.Point(left - 7.5, min(d["rect"].y0 for d in reds) - 7.5)
    boxes = [i[1] for d in blacks for i in d["items"] if i[0] == "re"]
    assert len(boxes) == 1, "the sheet's box is placed as vectors"
    assert boxes[0].x0 == pytest.approx(corner.x + 20, abs=0.6)
    assert boxes[0].y0 == pytest.approx(corner.y + 20, abs=0.6)
    assert boxes[0].width == pytest.approx(200, abs=0.6), "at the sheet's size"
    assert "1:50" not in page.get_text(), "cropped to the view"


def test_a_drawing_too_big_for_the_page_is_shrunk_to_fit(tmp_path):
    _sheet(tmp_path / "sheet.pdf")
    _drawing(tmp_path, "../sheet.pdf", view=[0, 0, 600, 400])
    page = _render(tmp_path)[0]
    sheet_edges = [d for d in page.get_drawings() if d.get("color") == (0.0, 0.0, 0.0)]
    assert sheet_edges
    width = max(d["rect"].x1 for d in sheet_edges) - min(d["rect"].x0 for d in sheet_edges)
    assert width < 450 * 0.9  # the 450 pt span of the sheet's lines, made smaller


def test_a_missing_sheet_is_an_error_that_says_so(tmp_path):
    from ymprint.errors import BlockError

    _drawing(tmp_path, "../gone.pdf")
    with pytest.raises(Exception) as info:
        _render(tmp_path)
    assert "gone.pdf" in str(info.value)
    assert isinstance(info.value, BlockError) or "isn't there" in str(info.value)


# ---- The daemon -----------------------------------------------------------------------


def test_the_daemon_gives_a_pdfs_pages_and_a_page_to_draw_over(tmp_path):
    import io

    from ymprint.cli.daemon import run_daemon

    pdf = _sheet(tmp_path / "sheet.pdf")
    requests = [
        {"id": 1, "cmd": "pdf", "path": str(pdf), "thumbs": 40},
        {"id": 2, "cmd": "underlay", "path": str(pdf), "page": 1, "image_px": 300},
        {"id": 3, "cmd": "underlay", "path": str(pdf), "page": 9},
        {"id": 4, "cmd": "pdf", "path": str(tmp_path / "gone.pdf")},
        {"id": 5, "cmd": "underlay", "path": str(pdf), "page": 1, "image_px": -1},
    ]
    stdout = io.StringIO()
    run_daemon(Ymprint(), stdin=io.StringIO("".join(json.dumps(r) + "\n" for r in requests)), stdout=stdout, watch=False)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert "underlay" in lines[0]["features"]
    events = {e.get("id"): e for e in lines}
    assert events[1]["event"] == "pdf" and events[1]["pages"][0]["size"] == [600, 400]
    assert events[2]["event"] == "underlay" and len(events[2]["lines"]) == 6 and events[2]["scales"]
    assert events[3]["event"] == "error" and "no page 9" in events[3]["message"]
    assert events[4]["event"] == "error" and "no such PDF" in events[4]["message"]
    assert events[5]["event"] == "error" and "image_px" in events[5]["message"]
