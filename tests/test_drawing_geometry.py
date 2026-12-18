"""A drawing's geometry as shapely objects, for an _img block's namespace."""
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
from ymprint.drawing_geometry import NoGeometry, QUAD_SEGS, read_geometry, shapes_to_geometry  # noqa: E402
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
    plate = ctx["vars"]["plate"]
    assert isinstance(plate, GeometryCollection)
    assert plate.geoms[0].area == pytest.approx(0.06)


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
    assert ctx["vars"]["plate"].geoms[0].area == pytest.approx(0.06)
