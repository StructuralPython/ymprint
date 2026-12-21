"""A PDF page under a drawing: what the drawing editor needs to show it and snap
to it, and what printing needs to place it.

The drawing editor (ymdraw) shows a page of an architect's PDF under a drawing
and snaps to its lines. It asks the daemon (``pdf`` and ``underlay`` requests)
for the page as an image and for its lines, cleaned up so there are a few
thousand of them rather than tens of thousands:

- each segment of a path (lines, rectangles and quads; curves are flattened);
- rounded to 0.01 pt, so the same line drawn twice is one line;
- lines along the same line that overlap or touch, merged into one;
- lines shorter than HATCH_PT dropped: hatching and patterns, which are
  thousands of tiny lines, are nothing to snap to;
- small filled shapes with no outline (text drawn as outlines) left out.

Coordinates are the page's as it is shown, in points, from its top-left
corner: a rotated page's are turned with it.

Printing places the page itself (vectors, not the image) under the drawing:
see place_underlays.
"""
from __future__ import annotations

import base64
import collections
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf as mu

# Lines shorter than this (points) are hatching, not edges.
HATCH_PT = 2.0
# A filled shape without an outline smaller than this (points) is text.
GLYPH_PT = 10.0
# Pieces a curve is flattened into.
CURVE_PIECES = 8
# The longest side of the page's image, in pixels.
MAX_IMAGE_PX = 6000
# The most lines sent; past it, the shortest go first.
MAX_LINES = 20000

# "1/4" = 1'-0"", "1 1/2" = 1'-0"", "3/16"=1'", "1:50", "1 : 100", "SCALE 1:20"
_SCALE_TEXT = re.compile(
    r"""(?P<imp>(?:\d+\s+)?\d+(?:/\d+)?\s*(?:"|''|”|″)\s*=\s*\d+\s*(?:'|’|′)\s*-?\s*(?:0\s*(?:"|''|”|″))?)"""
    r"""|(?P<met>\b1\s*:\s*\d{1,4}\b)""",
)


class UnderlayError(ValueError):
    """A PDF or page that can't be used as an underlay, with what to do."""


def open_pdf(path: str | Path) -> mu.Document:
    path = Path(path)
    if not path.is_file():
        raise UnderlayError(f"no such PDF: {path}")
    try:
        doc = mu.open(str(path))
    except Exception as exc:  # pymupdf raises its own types
        raise UnderlayError(f"{path.name} couldn't be opened as a PDF: {exc}") from exc
    if not doc.is_pdf:
        raise UnderlayError(f"{path.name} isn't a PDF")
    if doc.needs_pass:
        raise UnderlayError(f"{path.name} is password-protected")
    return doc


def _page(doc: mu.Document, number: int, path: Path) -> mu.Page:
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= doc.page_count:
        raise UnderlayError(f"{path.name} has no page {number!r}: its pages are 1 to {doc.page_count}")
    return doc[number - 1]


def pdf_pages(path: str | Path, thumb_px: int = 0) -> dict:
    """A PDF's pages: {"pages": [{"page", "size", "label", "rotation", "thumb"?}]} (sizes in points, as shown)."""
    path = Path(path)
    doc = open_pdf(path)
    pages = []
    for page in doc:
        entry: dict[str, Any] = {
            "page": page.number + 1,
            "size": [round(page.rect.width, 2), round(page.rect.height, 2)],
            "label": page.get_label() or "",
            "rotation": page.rotation,
        }
        if thumb_px:
            entry["thumb"] = _image(page, thumb_px / max(page.rect.width, page.rect.height) * 72, None)
        pages.append(entry)
    return {"pages": pages}


def _image(page: mu.Page, dpi: float, clip: mu.Rect | None) -> str:
    """The page (or the part in 'clip') as a PNG data URL."""
    pix = page.get_pixmap(dpi=max(1, round(dpi)), clip=clip, alpha=False)
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")


def page_underlay(path: str | Path, number: int, *, image_px: int = MAX_IMAGE_PX, lines: bool = True,
                  clip: list[float] | None = None) -> dict:
    """
    What the drawing editor needs of a page: its size (points), an image of it
    (or of 'clip' only, [x0, y0, x1, y1] in points), its cleaned lines and
    curves, and where the text names a scale.

    {"size": [w, h], "image": {"url", "box": [x0, y0, x1, y1], "dpi"},
     "lines": [[x0, y0, x1, y1], ...], "curves": [[x, y, x, y, ...], ...],
     "scales": [{"text": "1/2\\" = 1'-0\\"", "box": [...]}], "counts": {...}}
    """
    path = Path(path)
    doc = open_pdf(path)
    page = _page(doc, number, path)
    rect = page.rect
    box = mu.Rect(rect)
    if clip is not None:
        if not (isinstance(clip, (list, tuple)) and len(clip) == 4 and all(isinstance(v, (int, float)) for v in clip)):
            raise UnderlayError("'clip' is [x0, y0, x1, y1] in points")
        box = mu.Rect(*clip) & rect
        if box.is_empty:
            raise UnderlayError("'clip' is outside the page")
    dpi = min(600.0, image_px / max(box.width, box.height) * 72)
    # get_pixmap's clip is in the page's rotated coordinates too (as shown).
    image = {"url": _image(page, dpi, None if clip is None else box), "box": _box(box), "dpi": round(dpi, 1)}
    result: dict[str, Any] = {"page": number, "size": [round(rect.width, 2), round(rect.height, 2)], "image": image}
    if lines:
        found = page_lines(page)
        result.update(lines=found.lines, curves=found.curves, scales=scale_notes(page), counts=found.counts)
    return result


@dataclass
class PageLines:
    lines: list[list[float]]
    curves: list[list[float]]
    counts: dict[str, int]


def page_lines(page: mu.Page) -> PageLines:
    """The page's lines and curves, cleaned up for snapping (see the module's docstring)."""
    turn = page.rotation_matrix  # unrotated page space → as shown
    raw: list[tuple[float, float, float, float]] = []
    curves: list[list[float]] = []
    skipped_glyphs = 0
    for path in page.get_drawings():
        r = path.get("rect")
        if path.get("type") == "f" and r is not None and max(r.width, r.height) < GLYPH_PT:
            skipped_glyphs += 1
            continue
        curve: list[float] = []
        for item in path["items"]:
            op = item[0]
            if op == "c":
                pts = [p * turn for p in _flatten(*item[1:5])]
                if curve and math.isclose(curve[-2], pts[0].x, abs_tol=0.01) and math.isclose(curve[-1], pts[0].y, abs_tol=0.01):
                    pts = pts[1:]
                curve.extend(v for p in pts for v in (round(p.x, 2), round(p.y, 2)))
                continue
            if curve:
                curves.append(curve)
                curve = []
            if op == "l":
                a, b = item[1] * turn, item[2] * turn
                raw.append((a.x, a.y, b.x, b.y))
            elif op == "re":
                q = item[1].quad * turn
                raw.extend(_quad_edges(q))
            elif op == "qu":
                raw.extend(_quad_edges(item[1] * turn))
        if curve:
            curves.append(curve)
    lines = clean_segments(raw)
    curves = [c for c in curves if _polyline_length(c) >= HATCH_PT]
    return PageLines(
        lines=lines,
        curves=curves,
        counts={"segments": len(raw), "lines": len(lines), "curves": len(curves), "glyphs_skipped": skipped_glyphs},
    )


def _quad_edges(q: mu.Quad) -> list[tuple[float, float, float, float]]:
    pts = [q.ul, q.ur, q.lr, q.ll]
    return [(pts[i].x, pts[i].y, pts[(i + 1) % 4].x, pts[(i + 1) % 4].y) for i in range(4)]


def _flatten(p0: mu.Point, p1: mu.Point, p2: mu.Point, p3: mu.Point) -> list[mu.Point]:
    out = []
    for i in range(CURVE_PIECES + 1):
        t = i / CURVE_PIECES
        u = 1 - t
        out.append(p0 * (u ** 3) + p1 * (3 * u * u * t) + p2 * (3 * u * t * t) + p3 * (t ** 3))
    return out


def _polyline_length(c: list[float]) -> float:
    return sum(math.hypot(c[i + 2] - c[i], c[i + 3] - c[i + 1]) for i in range(0, len(c) - 2, 2))


def clean_segments(segments, hatch: float = HATCH_PT, limit: int = MAX_LINES) -> list[list[float]]:
    """
    Segments (x0, y0, x1, y1) as few lines: deduplicated at 0.01 pt, lines on
    the same line merged where they overlap or touch, then those shorter than
    'hatch' dropped. At most 'limit', the longest kept.
    """
    q = lambda v: round(v, 2)  # noqa: E731
    unique = set()
    for x0, y0, x1, y1 in segments:
        a, b = (q(x0), q(y0)), (q(x1), q(y1))
        if a == b:
            continue
        unique.add((a, b) if a < b else (b, a))
    groups: dict[tuple[float, float], list[tuple[float, float, float, float]]] = collections.defaultdict(list)
    for a, b in unique:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        if ux < 0 or (ux == 0 and uy < 0):
            ux, uy = -ux, -uy
        # The line's direction (to 0.1°) and distance from the origin (to 0.05 pt).
        angle = round(math.degrees(math.atan2(uy, ux)), 1) % 180.0
        offset = round((-uy * a[0] + ux * a[1]) * 20) / 20
        s0, s1 = sorted((ux * a[0] + uy * a[1], ux * b[0] + uy * b[1]))
        groups[(angle, offset)].append((s0, s1, ux, uy))
    lines = []
    for (_, offset), items in groups.items():
        items.sort()
        ux, uy = items[0][2], items[0][3]
        nx, ny = -uy, ux
        start, end = items[0][0], items[0][1]
        for s0, s1, _, _ in items[1:] + [(math.inf, math.inf, 0, 0)]:
            if s0 <= end + 0.05:
                end = max(end, s1)
                continue
            if end - start >= hatch:
                lines.append([
                    round(start * ux + offset * nx, 2), round(start * uy + offset * ny, 2),
                    round(end * ux + offset * nx, 2), round(end * uy + offset * ny, 2),
                ])
            start, end = s0, s1
    if len(lines) > limit:
        lines.sort(key=lambda l: -math.hypot(l[2] - l[0], l[3] - l[1]))
        lines = lines[:limit]
    return lines


def scale_notes(page: mu.Page) -> list[dict]:
    """Where the page's text names a scale ("1/4" = 1'-0"", "1:50"): the text and its box (points, as shown)."""
    found = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = " ".join("".join(span["text"] for span in line["spans"]).split())
            for m in _SCALE_TEXT.finditer(text):
                found.append({"text": m.group(0).strip(), "box": _box(mu.Rect(line["bbox"]))})
    return found


def _box(r: mu.Rect) -> list[float]:
    return [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]


# ---- Printing ---------------------------------------------------------------------


@dataclass
class Underlay:
    """Where a drawing's underlay prints: on 'page_index' (0-based), in 'rect' (points, top-left origin)."""
    pdf: Path
    page: int  # 1-based
    view: tuple[float, float, float, float]  # the part of the page shown, points as shown
    page_index: int = -1
    rect: tuple[float, float, float, float] | None = None


def place_underlays(out_page: mu.Page, underlays: list[Underlay], cache: dict[Path, mu.Document]) -> None:
    """Shows each underlay's view of its page, as vectors, in its rect on 'out_page' (before the page's content)."""
    for u in underlays:
        doc = cache.get(u.pdf)
        if doc is None:
            doc = cache[u.pdf] = open_pdf(u.pdf)
        src = _page(doc, u.page, u.pdf)
        # show_pdf_page's clip is in the source page's unrotated space.
        clip = mu.Rect(u.view) * src.derotation_matrix
        out_page.show_pdf_page(mu.Rect(u.rect), doc, pno=u.page - 1, clip=clip, rotate=-src.rotation, keep_proportion=False)
