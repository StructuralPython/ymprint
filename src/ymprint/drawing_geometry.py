"""
The geometry of a ymdraw drawing, for a `_drawing` block's `namespace`: a list
of Drawing objects, one for each shape drawn (lines, boxes, diamonds, ellipses,
freehand), without the annotation (text, arrows, dimensions, leaders,
callouts). A Drawing is modelled on papermodels' Annotation: how the shape is
drawn (colours, lineweight, linetype, opacity, its label), with its shapely
geometry in `.geometry`.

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
from dataclasses import dataclass, field
from typing import Any, Optional

GEOMETRY_ID = "ymdraw-geometry"
QUAD_SEGS = 16  # segments per quarter turn, as beamz9000's buffer(quad_segs=16)


@dataclass(frozen=True)
class Drawing:
    """
    One shape from a ymdraw drawing: its geometry and how it's drawn.

    'object_type': What was drawn, which says which geometry it has before it's made:
        "rectangle", "diamond", "ellipse" or "polygon" (a closed line or freehand loop)
        are a Polygon; "linestring" (a line segment or polyline) or "freedraw" (open
        freehand) a LineString. See POLYGON_TYPES and LINESTRING_TYPES.
    'geometry': The shapely geometry, in the drawing's unit (feet and inches: inches), y up.
    'text': The shape's label (text placed in it), or "".
    'line_color': RGB line color, each component in [0, 1].
    'fill_color': RGB fill color, each component in [0, 1], or None for no fill.
    'fill_style': How the fill is drawn: "solid", "hachure", "cross-hatch" or "zigzag".
    'line_type': The linetype's name ("hidden", "center", "dot"...), or None for a continuous line.
    'line_weight': Lineweight in millimetres on paper.
    'line_opacity': Line opacity in [0, 1].
    'fill_opacity': Fill opacity in [0, 1].
    'properties': Named values typed for the shape in the drawing editor's
        Properties ("mark: B1" gives {"mark": "B1"}); values are text, as typed.
        A line without a colon is a tag, with the value "".
    'local_id': Index of the shape in the drawing's list.
    'element_id': The shape's id in the drawing.

    Two drawings compare equal when their geometry and all of their visual
    properties match; 'properties', 'local_id' and 'element_id' are not compared,
    so a legend's shape can be matched to the shapes drawn like it.

    A drawing saved before ymdraw 0.3 has no style: everything but
    'object_type', 'geometry' and 'local_id' is None ('text': "").
    """

    object_type: str
    geometry: Any
    text: str = ""
    line_color: Optional[tuple[float, float, float]] = None
    fill_color: Optional[tuple[float, float, float]] = None
    fill_style: Optional[str] = None
    line_type: Optional[str] = None
    line_weight: Optional[float] = None
    line_opacity: Optional[float] = None
    fill_opacity: Optional[float] = None
    properties: dict[str, str] = field(default_factory=dict, compare=False)
    local_id: int = field(default=0, compare=False)
    element_id: Optional[str] = field(default=None, compare=False)


def _rgb(color: Any) -> Optional[tuple[float, float, float]]:
    """A CSS color ("#e03131", "#e03", "red") as RGB in [0, 1]; None for none or one that can't be read."""
    if not isinstance(color, str) or not color or color == "transparent":
        return None
    text = color.strip()
    if text.startswith("#") and len(text) in (4, 5):  # #rgb, #rgba
        text = "#" + "".join(ch * 2 for ch in text[1:])
    if text.startswith("#") and len(text) in (7, 9):
        try:
            if len(text) == 9 and int(text[7:9], 16) == 0:
                return None
            return tuple(round(int(text[i:i + 2], 16) / 255, 4) for i in (1, 3, 5))
        except ValueError:
            return None
    try:
        from reportlab.lib.colors import toColor

        c = toColor(text)
        return (round(c.red, 4), round(c.green, 4), round(c.blue, 4))
    except Exception:
        return None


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


def _shape_geometry(s: dict[str, Any]):
    """One shape's shapely geometry, or None if it has too few points."""
    from shapely import affinity
    from shapely.geometry import LineString, Point, Polygon

    kind = s.get("type")
    if kind == "ellipse":
        (cx, cy), (rx, ry) = s["center"], s["radii"]
        g = Point(0.0, 0.0).buffer(1.0, quad_segs=QUAD_SEGS)
        g = affinity.scale(g, rx, ry, origin=(0, 0))
        g = affinity.rotate(g, s.get("angle", 0.0), origin=(0, 0))
        return affinity.translate(g, cx, cy)
    if kind == "polygon":
        pts = [tuple(p) for p in s["points"]]
        return Polygon(_filleted(pts, s.get("corner_radius", 0.0)))
    if kind == "line":
        pts = [tuple(p) for p in s["points"]]
        if s.get("curved"):
            pts = _catmull_rom(pts + [pts[0]] if s.get("closed") else pts)
        if _is_closed(s):
            return Polygon(pts)
        if len(pts) >= 2:
            return LineString(pts)
    return None


POLYGON_TYPES = frozenset({"rectangle", "diamond", "ellipse", "polygon"})
LINESTRING_TYPES = frozenset({"linestring", "freedraw"})

# Drawings saved before ymdraw 0.3 don't say what was drawn: the nearest guess.
_KIND_OF_TYPE = {"ellipse": "ellipse", "polygon": "rectangle", "line": "linestring"}


def _object_type(s: dict[str, Any]) -> str:
    """The shape's object_type: a closed line or freehand loop is a "polygon"; a line, a "linestring"."""
    kind = s.get("kind") or _KIND_OF_TYPE.get(s.get("type"), s.get("type", ""))
    if s.get("type") == "line":
        if _is_closed(s):
            return "polygon"
        return "freedraw" if kind == "freedraw" else "linestring"
    return kind


def _is_closed(s: dict[str, Any]) -> bool:
    """Whether a line shape makes a Polygon: closed, with at least three points (a curve has enough)."""
    return bool(s.get("closed")) and (len(s.get("points", [])) >= 3 or bool(s.get("curved")) and len(s.get("points", [])) >= 2)


def shapes_to_drawings(data: dict[str, Any]) -> list[Drawing]:
    """The drawing's shapes as Drawing objects, in the order they were drawn."""
    out: list[Drawing] = []
    for s in data.get("shapes", []):
        geom = _shape_geometry(s)
        if geom is None:
            continue
        styled = "line_color" in s
        opacity = s.get("opacity")
        line_type = s.get("line_type")
        out.append(Drawing(
            object_type=_object_type(s),
            geometry=geom,
            text=s.get("text") or "",
            line_color=_rgb(s.get("line_color")),
            fill_color=_rgb(s.get("fill_color")),
            fill_style=s.get("fill_style") if styled else None,
            line_type=None if line_type in (None, "continuous") else line_type,
            line_weight=float(s["line_weight"]) if s.get("line_weight") is not None else None,
            line_opacity=float(opacity) if opacity is not None else None,
            fill_opacity=float(opacity) if opacity is not None else None,
            properties={str(k): str(v) for k, v in (s.get("properties") or {}).items()},
            local_id=len(out),
            element_id=s.get("id"),
        ))
    return out


def shapes_to_geometry(data: dict[str, Any]):
    """The drawing's shapes as one shapely GeometryCollection, without their style."""
    from shapely.geometry import GeometryCollection

    return GeometryCollection([d.geometry for d in shapes_to_drawings(data)])


def drawing_geometry(svg: str | pathlib.Path) -> list[Drawing]:
    """A ymdraw drawing's shapes as Drawing objects."""
    return shapes_to_drawings(read_geometry(svg))
