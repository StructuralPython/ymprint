"""
The geometry of a ymdraw drawing as shapely objects, for an `_img` block's
`namespace`: a GeometryCollection of what was drawn (lines, boxes, diamonds,
ellipses, freehand), without the annotation (text, arrows, dimensions,
leaders, callouts).

ymdraw writes the geometry into the SVG when it saves (a <metadata
id="ymdraw-geometry"> holding JSON): world lengths in the drawing's unit (feet
and inches: inches), y up, the origin at the lower left of the bounds. Curves
are discretized here, the way beamz9000 does it: circles and ellipses from
Point.buffer(1, quad_segs=16), scaled and turned with shapely.affinity; arcs
(rounded corners, curved lines) from np.linspace, 16 segments a quarter turn.
"""

from __future__ import annotations

import json
import math
import pathlib
import xml.etree.ElementTree as ET
from typing import Any

GEOMETRY_ID = "ymdraw-geometry"
QUAD_SEGS = 16  # segments per quarter turn, as beamz9000's buffer(quad_segs=16)


class NoGeometry(ValueError):
    """The SVG isn't a ymdraw drawing saved with its geometry."""


def read_geometry(svg: str | pathlib.Path) -> dict[str, Any]:
    """The JSON ymdraw wrote into the drawing."""
    text = pathlib.Path(svg).read_text(encoding="utf-8")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise NoGeometry(f"it isn't valid SVG ({exc})") from exc
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "metadata" and node.get("id") == GEOMETRY_ID:
            try:
                data = json.loads(node.text or "")
            except json.JSONDecodeError as exc:
                raise NoGeometry(f"its geometry can't be read ({exc})") from exc
            if data.get("version") != 1:
                raise NoGeometry(f"its geometry is version {data.get('version')}, newer than this ymprint reads")
            return data
    raise NoGeometry("it has no geometry: open it in the drawing editor and save it again")


def _arc(center: tuple[float, float], radius: float, start: float, sweep: float) -> list[tuple[float, float]]:
    """Points along an arc (radians, counter-clockwise for a positive sweep), ends included."""
    import numpy as np

    n = max(2, math.ceil(QUAD_SEGS * abs(sweep) / (math.pi / 2)) + 1)
    angles = np.linspace(start, start + sweep, n)
    return [(center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)) for a in angles]


def _filleted(points: list[tuple[float, float]], radius: float) -> list[tuple[float, float]]:
    """A polygon's ring with each corner rounded to 'radius' (as far as its sides allow)."""
    if radius <= 0:
        return points
    n = len(points)
    out: list[tuple[float, float]] = []
    for i in range(n):
        v, a, b = points[i], points[i - 1], points[(i + 1) % n]
        u1 = (a[0] - v[0], a[1] - v[1])
        u2 = (b[0] - v[0], b[1] - v[1])
        l1, l2 = math.hypot(*u1), math.hypot(*u2)
        if l1 == 0 or l2 == 0:
            continue
        u1, u2 = (u1[0] / l1, u1[1] / l1), (u2[0] / l2, u2[1] / l2)
        half = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))) / 2
        if half < 1e-9 or abs(half - math.pi / 2) < 1e-9:
            out.append(v)
            continue
        r = min(radius, math.tan(half) * min(l1, l2) / 2)
        d = r / math.tan(half)
        bis = (u1[0] + u2[0], u1[1] + u2[1])
        bl = math.hypot(*bis)
        c = (v[0] + bis[0] / bl * r / math.sin(half), v[1] + bis[1] / bl * r / math.sin(half))
        t1 = (v[0] + u1[0] * d, v[1] + u1[1] * d)
        t2 = (v[0] + u2[0] * d, v[1] + u2[1] * d)
        a1 = math.atan2(t1[1] - c[1], t1[0] - c[0])
        a2 = math.atan2(t2[1] - c[1], t2[0] - c[0])
        sweep = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi  # the short way round
        out.extend(_arc(c, r, a1, sweep))
    return out


def _catmull_rom(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """A curved line through its points, as Excalidraw (rough.js) draws it, sampled with np.linspace."""
    import numpy as np

    if len(points) < 3:
        return points
    p = [points[0], *points, points[-1]]
    out = [points[0]]
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        b1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        b2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        for t in np.linspace(0, 1, QUAD_SEGS + 1)[1:]:
            s = 1 - t
            out.append((
                s**3 * p1[0] + 3 * s * s * t * b1[0] + 3 * s * t * t * b2[0] + t**3 * p2[0],
                s**3 * p1[1] + 3 * s * s * t * b1[1] + 3 * s * t * t * b2[1] + t**3 * p2[1],
            ))
    return out


def shapes_to_geometry(data: dict[str, Any]):
    """The drawing's shapes as a shapely GeometryCollection."""
    from shapely import affinity
    from shapely.geometry import GeometryCollection, LineString, Point, Polygon

    geoms = []
    for s in data.get("shapes", []):
        kind = s.get("type")
        if kind == "ellipse":
            (cx, cy), (rx, ry) = s["center"], s["radii"]
            g = Point(0.0, 0.0).buffer(1.0, quad_segs=QUAD_SEGS)
            g = affinity.scale(g, rx, ry, origin=(0, 0))
            g = affinity.rotate(g, s.get("angle", 0.0), origin=(0, 0))
            geoms.append(affinity.translate(g, cx, cy))
        elif kind == "polygon":
            pts = [tuple(p) for p in s["points"]]
            geoms.append(Polygon(_filleted(pts, s.get("corner_radius", 0.0))))
        elif kind == "line":
            pts = [tuple(p) for p in s["points"]]
            if s.get("curved"):
                pts = _catmull_rom(pts + [pts[0]] if s.get("closed") else pts)
            if s.get("closed") and len(pts) >= 3:
                geoms.append(Polygon(pts))
            elif len(pts) >= 2:
                geoms.append(LineString(pts))
    return GeometryCollection(geoms)


def drawing_geometry(svg: str | pathlib.Path):
    """A ymdraw drawing's geometry as a shapely GeometryCollection."""
    return shapes_to_geometry(read_geometry(svg))
