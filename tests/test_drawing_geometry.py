"""A drawing's shapes as Drawing objects (shapely geometry and style), for a namespace."""
import json
import math
import pathlib

import pytest

shapely = pytest.importorskip("shapely")
from shapely.geometry import GeometryCollection, LineString, Polygon  # noqa: E402

from ymprint import report_reader  # noqa: F401,E402  (registers blocks)
from ymprint.blocks import convert_blocks  # noqa: E402
from ymprint.config.config_loaders import load_report_config  # noqa: E402
from ymprint.context_builder import build_context  # noqa: E402
from ymprint.drawing_geometry import LINESTRING_TYPES, POLYGON_TYPES, Drawing, NoGeometry, QUAD_SEGS, read_geometry, shapes_to_drawings, shapes_to_geometry  # noqa: E402
from ymprint.errors import BlockError  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def ctx():
    styles, tbl, doc = load_report_config()
    return build_context({}, styles, doc, tbl, {}, REPO_ROOT / "report.yml", REPO_ROOT / "report.pdf", None)


def _drawing(tmp_path, shapes, units="m", name="plate.svg"):
    meta = json.dumps({"version": 1, "units": units, "shapes": shapes})
    path = tmp_path / name
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50" '
        'data-ymdraw="1" data-ymdraw-scale="1:50" data-ymdraw-unit="m">'
        '<line x1="0" y1="0" x2="100" y2="50" stroke="black"/>'
        f'<metadata id="ymdraw-geometry">{meta}</metadata></svg>',
        encoding="utf-8",
    )
    return path


def test_shapes_become_lines_and_polygons():
    gc = shapes_to_geometry({"version": 1, "shapes": [
        {"type": "polygon", "points": [[0, 2], [4, 2], [4, 0], [0, 0]], "corner_radius": 0},
        {"type": "line", "points": [[0, 2], [4, 2]], "closed": False, "curved": False},
        {"type": "line", "points": [[0, 0], [1, 0], [1, 1]], "closed": True, "curved": False},
    ]})
    assert isinstance(gc, GeometryCollection)
    box, beam, loop = gc.geoms
    assert isinstance(box, Polygon) and box.area == pytest.approx(8)
    assert isinstance(beam, LineString) and beam.length == pytest.approx(4)
    assert isinstance(loop, Polygon) and loop.area == pytest.approx(0.5)


def test_circles_and_ellipses_are_discretized_as_beamz9000_does():
    circle, ellipse = shapes_to_geometry({"version": 1, "shapes": [
        {"type": "ellipse", "center": [5, 5], "radii": [1, 1], "angle": 0},
        {"type": "ellipse", "center": [0, 0], "radii": [2, 1], "angle": 90},
    ]}).geoms
    # Point.buffer(1, quad_segs=16): 64 sides, scaled and turned with shapely.affinity.
    assert len(circle.exterior.coords) == 4 * QUAD_SEGS + 1
    assert circle.area == pytest.approx(math.pi, rel=2e-3)
    assert circle.centroid.x == pytest.approx(5) and circle.centroid.y == pytest.approx(5)
    minx, miny, maxx, maxy = ellipse.bounds  # turned 90°: tall, not wide
    assert (maxx - minx, maxy - miny) == (pytest.approx(2), pytest.approx(4))


def test_rounded_corners_are_arcs():
    (box,) = shapes_to_geometry({"version": 1, "shapes": [
        {"type": "polygon", "points": [[0, 0], [10, 0], [10, 4], [0, 4]], "corner_radius": 1},
    ]}).geoms
    assert box.area == pytest.approx(40 - (4 - math.pi), rel=1e-3)  # four corners lose (1 - π/4) each
    assert box.bounds == pytest.approx((0, 0, 10, 4))


def test_a_curved_line_passes_through_its_points():
    (curve,) = shapes_to_geometry({"version": 1, "shapes": [
        {"type": "line", "points": [[0, 0], [5, 3], [10, 0]], "closed": False, "curved": True},
    ]}).geoms
    coords = list(curve.coords)
    assert coords[0] == (0, 0) and coords[-1] == pytest.approx((10, 0))
    assert any(c == pytest.approx((5, 3)) for c in coords)
    assert len(coords) == 2 * QUAD_SEGS + 1


def test_the_img_block_puts_the_geometry_in_its_namespace(ctx, tmp_path):
    path = _drawing(tmp_path, [{"type": "polygon", "points": [[0, 0.3], [0.2, 0.3], [0.2, 0], [0, 0]], "corner_radius": 0}])
    convert_blocks("_img", {"source": str(path), "namespace": "plate"}, ctx)
    (plate,) = ctx["vars"]["plate"]
    assert isinstance(plate, Drawing)
    assert plate.geometry.area == pytest.approx(0.06)


def test_a_namespace_needs_a_drawing_with_geometry(ctx, tmp_path):
    plain = tmp_path / "plain.svg"
    plain.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10"/>', encoding="utf-8")
    with pytest.raises(BlockError, match="save it again"):
        convert_blocks("_img", {"source": str(plain), "namespace": "g"}, ctx)
    with pytest.raises(BlockError, match="needs a drawing"):
        convert_blocks("_img", {"source": str(REPO_ROOT / "ymprintlogosmall.png"), "namespace": "g"}, ctx)


def test_read_geometry_refuses_a_newer_version(tmp_path):
    path = tmp_path / "new.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg"><metadata id="ymdraw-geometry">{"version": 2}</metadata></svg>', encoding="utf-8")
    with pytest.raises(NoGeometry, match="newer"):
        read_geometry(path)


def test_the_drawing_block_puts_the_geometry_in_its_namespace(ctx, tmp_path):
    path = _drawing(tmp_path, [{"type": "polygon", "points": [[0, 0.3], [0.2, 0.3], [0.2, 0], [0, 0]], "corner_radius": 0}])
    convert_blocks("_drawing", {"source": str(path), "namespace": "plate", "caption": "Plate"}, ctx)
    assert ctx["vars"]["plate"][0].geometry.area == pytest.approx(0.06)


STYLE = {"line_color": "#e03131", "fill_color": "#a5d8ff", "fill_style": "hachure", "line_weight": 0.35,
         "line_type": "center", "opacity": 0.6}


def test_each_shape_is_a_drawing_with_its_style():
    col, wall, bolt = shapes_to_drawings({"version": 1, "shapes": [
        {"type": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]], "corner_radius": 0,
         "id": "c1", "kind": "rectangle", "text": "C1", **STYLE},
        {"type": "line", "points": [[0, 0], [5, 0]], "closed": False, "curved": False, "id": "w", "kind": "line", "text": "",
         "line_color": "#1e1e1e", "fill_color": None, "fill_style": "solid", "line_weight": 0.7, "line_type": "continuous", "opacity": 1},
        {"type": "ellipse", "center": [3, 3], "radii": [0.1, 0.1], "angle": 0, "kind": "ellipse", "line_color": "#000", **{k: v for k, v in STYLE.items() if k != "line_color"}},
    ]})
    assert col == Drawing(object_type="rectangle", geometry=col.geometry, text="C1", line_color=(0.8784, 0.1922, 0.1922),
                          fill_color=(0.6471, 0.8471, 1.0), fill_style="hachure", line_type="center", line_weight=0.35,
                          line_opacity=0.6, fill_opacity=0.6)
    assert (col.local_id, col.element_id) == (0, "c1")
    assert isinstance(col.geometry, Polygon) and col.geometry.area == pytest.approx(1)
    assert isinstance(wall.geometry, LineString)
    assert wall.object_type == "linestring"
    assert (wall.fill_color, wall.line_type, wall.line_weight, wall.local_id) == (None, None, 0.7, 1)
    assert bolt.object_type == "ellipse" and bolt.line_color == (0.0, 0.0, 0.0)


def test_drawings_alike_are_equal_whatever_their_ids():
    box = {"type": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]], "corner_radius": 0, "kind": "rectangle", **STYLE}
    a, b, c = shapes_to_drawings({"version": 1, "shapes": [{**box, "id": "a"}, {**box, "id": "b"}, {**box, "id": "c", "line_type": "hidden"}]})
    assert a == b and a.local_id != b.local_id
    assert a != c
    assert len({a, b, c}) == 2  # hashable, as papermodels' Annotation is compared


def test_a_drawing_saved_before_styles_has_none():
    (old,) = shapes_to_drawings({"version": 1, "shapes": [
        {"type": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]], "corner_radius": 0}]})
    assert old.object_type == "rectangle" and old.geometry.area == pytest.approx(1)
    assert (old.text, old.line_color, old.fill_color, old.line_type, old.line_weight, old.line_opacity) == ("", None, None, None, None, None)


def test_the_object_type_says_polygon_or_linestring():
    pts = [[0, 0], [2, 0], [2, 1]]
    line = {"type": "line", "closed": False, "curved": False}
    drawn = shapes_to_drawings({"version": 1, "shapes": [
        {**line, "points": pts, "kind": "line"},
        {**line, "points": pts, "kind": "line", "closed": True},
        {**line, "points": pts, "kind": "freedraw"},
        {**line, "points": pts, "kind": "freedraw", "closed": True},
        {**line, "points": pts[:2], "kind": "line", "closed": True},  # two points: no polygon
        {**line, "points": pts, "kind": "line", "closed": True, "curved": True},
        {**line, "points": pts, "closed": True},  # saved before ymdraw 0.3
        {**line, "points": pts},
    ]})
    assert [d.object_type for d in drawn] == [
        "linestring", "polygon", "freedraw", "polygon", "linestring", "polygon", "polygon", "linestring"]
    for d in drawn:
        expected = Polygon if d.object_type in POLYGON_TYPES else LineString
        assert d.object_type in POLYGON_TYPES | LINESTRING_TYPES and isinstance(d.geometry, expected)


def test_properties_typed_for_a_shape_come_with_it():
    box = {"type": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]], "corner_radius": 0, "kind": "rectangle", **STYLE}
    b1, b2, plain = shapes_to_drawings({"version": 1, "shapes": [
        {**box, "properties": {"mark": "B1", "load": "12 kN/m", "rolled": ""}},
        {**box, "properties": {"mark": "B2"}},
        {k: v for k, v in box.items() if k not in STYLE},  # saved before properties
    ]})
    assert b1.properties == {"mark": "B1", "load": "12 kN/m", "rolled": ""}
    assert plain.properties == {}
    assert b1 == b2 and len({b1, b2}) == 1  # drawn alike: properties aren't compared
