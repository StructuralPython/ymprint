"""Tests for the _img block: width_ratio (with scale_ratio alias), source/src, optional caption."""
import pathlib

import pytest

from ymprint import report_reader  # noqa: F401  (registers blocks)
from ymprint.blocks import convert_blocks
from ymprint.config.config_loaders import load_report_config
from ymprint.context_builder import build_context

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
IMAGE = REPO_ROOT / "ymprintlogosmall.png"


@pytest.fixture
def ctx():
    styles, tbl, doc = load_report_config()
    # source_path drives relative image resolution; point it at the repo root.
    return build_context(
        {}, styles, doc, tbl, {},
        REPO_ROOT / "report.yml", REPO_ROOT / "report.pdf", None,
    )


def _table_width(flowables):
    table = flowables[0]
    return table._colWidths[0]


def test_scale_ratio_alias_matches_width_ratio(ctx):
    a = convert_blocks("_img", {"src": str(IMAGE), "caption": "c", "scale_ratio": 0.3}, ctx)
    b = convert_blocks("_img", {"src": str(IMAGE), "caption": "c", "width_ratio": 0.3}, ctx)
    assert _table_width(a) == _table_width(b)


def test_width_ratio_scales_smaller_than_default(ctx):
    small = convert_blocks("_img", {"src": str(IMAGE), "caption": "c", "width_ratio": 0.2}, ctx)
    big = convert_blocks("_img", {"src": str(IMAGE), "caption": "c", "width_ratio": 0.8}, ctx)
    assert _table_width(small) < _table_width(big)


def _rows(flowables):
    return flowables[0]._cellvalues


def test_source_and_src_are_equivalent(ctx):
    a = convert_blocks("_img", {"source": str(IMAGE)}, ctx)
    b = convert_blocks("_img", {"src": str(IMAGE)}, ctx)
    assert _table_width(a) == _table_width(b)


def test_caption_is_optional(ctx):
    with_caption = convert_blocks("_img", {"source": str(IMAGE), "caption": "hi"}, ctx)
    without_caption = convert_blocks("_img", {"source": str(IMAGE)}, ctx)
    # caption present -> image row + caption row; absent -> image row only
    assert len(_rows(with_caption)) == 2
    assert len(_rows(without_caption)) == 1


def test_missing_source_raises_block_error(ctx):
    from ymprint.errors import BlockError
    with pytest.raises(BlockError):
        convert_blocks("_img", {"caption": "no image"}, ctx)


def test_relative_image_resolves_against_base_dir(tmp_path):
    styles, tbl, doc = load_report_config()
    # The document lives elsewhere (or nowhere): base_dir decides resolution.
    ctx = build_context(
        {}, styles, doc, tbl, {},
        None, tmp_path / "report.pdf", None,
        base_dir=REPO_ROOT,
    )
    assert ctx["base_dir"] == REPO_ROOT
    assert convert_blocks("_img", {"source": IMAGE.name}, ctx)


def test_base_dir_defaults_to_source_directory(ctx):
    assert ctx["base_dir"] == REPO_ROOT


def test_caption_renders_variables(ctx):
    ctx["vars"]["figure_no"] = 3
    flowables = convert_blocks("_img", {"source": str(IMAGE), "caption": "Figure {{ figure_no }}"}, ctx)
    assert _rows(flowables)[1][0].text == "Figure 3"


def test_matplotfig_caption_renders_variables(ctx):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, _ = plt.subplots(figsize=(2, 1))
    ctx["vars"]["caption"] = "Moment diagram"
    flowables = convert_blocks("_matplotfig", {"fig": fig, "caption": "{{ caption }}"}, ctx)
    assert _rows(flowables)[1][0].text == "Moment diagram"


def _figure(**kw):
    from matplotlib.figure import Figure

    fig = Figure(figsize=(3, 2))
    ax = fig.subplots()
    return fig, ax


def test_a_figure_prints_as_vector_graphics_at_its_scaled_size(ctx):
    pytest.importorskip("matplotlib")
    from reportlab.graphics.shapes import Drawing

    fig, ax = _figure()
    ax.plot([0, 1, 2], [0, 1, 4])
    flowables = convert_blocks("_matplotfig", {"fig": fig, "scale_ratio": 0.5}, ctx)
    figure = _rows(flowables)[0][0]
    assert isinstance(figure, Drawing)
    assert figure.width == pytest.approx(3 * 72 * 0.5)
    assert figure.height == pytest.approx(2 * 72 * 0.5)


def test_raster_prints_a_figure_as_an_image(ctx):
    pytest.importorskip("matplotlib")
    from reportlab.platypus import Image

    fig, ax = _figure()
    ax.plot([0, 1], [0, 1])
    flowables = convert_blocks("_matplotfig", {"fig": fig, "raster": True}, ctx)
    assert isinstance(_rows(flowables)[0][0], Image)


def test_figure_svg_is_the_same_for_the_same_figure():
    pytest.importorskip("matplotlib")
    from ymprint.blocks.matplotfig_block import figure_svg

    fig, ax = _figure()
    ax.plot([0, 1], [0, 1])
    ax.set_title("Title")
    first = figure_svg(fig)
    assert first == figure_svg(fig)
    assert b"<text" not in first  # text is drawn as outlines


def test_a_hatched_figure_prints_as_an_image_with_a_warning(ctx):
    pytest.importorskip("matplotlib")
    from reportlab.platypus import Image

    fig, ax = _figure()
    ax.bar(["A", "B"], [1, 2], hatch="//")
    with pytest.warns(UserWarning, match="hatching.*raster: true"):
        flowables = convert_blocks("_matplotfig", {"fig": fig}, ctx)
    assert isinstance(_rows(flowables)[0][0], Image)


def test_a_figure_with_many_markers_keeps_all_of_them(ctx):
    # svglib stops expanding <use> after its limits and drops what follows (here the
    # title); a figure's own SVG gets limits that fit its markers.
    pytest.importorskip("matplotlib")
    import warnings

    import numpy as np
    from reportlab.graphics.shapes import Drawing

    fig, ax = _figure()
    rng = np.random.default_rng(0)
    ax.scatter(rng.normal(size=15000), rng.normal(size=15000), s=1)
    ax.set_title("Title last")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        flowables = convert_blocks("_matplotfig", {"fig": fig}, ctx)
    figure = _rows(flowables)[0][0]
    assert isinstance(figure, Drawing)

    def count(node):
        return 1 + sum(count(c) for c in getattr(node, "contents", []))

    assert count(figure) > 15000


def test_too_many_markers_print_as_an_image_with_a_warning(ctx, monkeypatch):
    pytest.importorskip("matplotlib")
    from reportlab.platypus import Image

    from ymprint.blocks import matplotfig_block

    monkeypatch.setattr(matplotfig_block, "MAX_VECTOR_MARKERS", 50)
    fig, ax = _figure()
    ax.scatter(range(100), range(100))
    with pytest.warns(UserWarning, match=r"\d+ markers.*rasterized=True"):
        flowables = convert_blocks("_matplotfig", {"fig": fig}, ctx)
    assert isinstance(_rows(flowables)[0][0], Image)


def test_fig_must_be_a_figure(ctx):
    from ymprint.errors import BlockError

    with pytest.raises(BlockError, match="not a matplotlib Figure"):
        convert_blocks("_matplotfig", {"fig": 3}, ctx)


# --- SVG images and drawings -----------------------------------------------------------

MM = 72 / 25.4


def _svg(tmp_path, name, width_mm, height_mm, scale=None, text=False):
    attrs = f' data-ymdraw="1" data-ymdraw-scale="{scale}" data-ymdraw-unit="m"' if scale else ""
    body = '<line x1="0" y1="0" x2="100" y2="50" stroke="black"/>'
    if text:
        body += '<text x="10" y="20" font-family="Liberation Sans, sans-serif" font-size="12">4.20 m</text>'
    path = tmp_path / name
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" height="{height_mm}mm" '
        f'viewBox="0 0 100 50"{attrs}>{body}</svg>', encoding="utf-8")
    return path


def test_a_drawing_with_a_scale_prints_at_its_true_size(ctx, tmp_path):
    path = _svg(tmp_path, "plan.svg", 100, 50, scale="1:50")
    for ratio in (0.2, 1.0):
        table = convert_blocks("_img", {"source": str(path), "width_ratio": ratio}, ctx)[0]
        drawing = table._cellvalues[0][0]
        assert drawing.width == pytest.approx(100 * MM, abs=0.01)
        assert drawing.height == pytest.approx(50 * MM, abs=0.01)


def test_an_svg_without_a_scale_is_sized_like_an_image(ctx, tmp_path):
    path = _svg(tmp_path, "sketch.svg", 100, 50)
    small = convert_blocks("_img", {"source": str(path), "width_ratio": 0.5}, ctx)
    whole = convert_blocks("_img", {"source": str(path), "width_ratio": 1.0}, ctx)
    assert _table_width(small) == pytest.approx(50 * MM, abs=0.01)
    assert _table_width(whole) == pytest.approx(100 * MM, abs=0.01)
    huge = _svg(tmp_path, "huge.svg", 2000, 1000)
    assert _table_width(convert_blocks("_img", {"source": str(huge)}, ctx)) <= ctx_width(ctx) + 0.01


def ctx_width(ctx):
    from ymprint.blocks import content_box
    return content_box(ctx)["width"]


def test_a_drawing_too_big_for_the_page_at_its_scale_is_an_error(ctx, tmp_path):
    path = _svg(tmp_path, "site.svg", 2000, 1000, scale="1:20")
    with pytest.raises(Exception, match="prints at its true size"):
        convert_blocks("_img", {"source": str(path)}, ctx)


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_an_svg_has_its_caption_and_its_text_font(ctx, tmp_path):
    from svglib import fonts as svg_fonts

    path = _svg(tmp_path, "dims.svg", 100, 50, scale="1:50", text=True)
    rows = _rows(convert_blocks("_img", {"source": str(path), "caption": "Figure 1"}, ctx))
    assert len(rows) == 2
    # svglib now draws "Liberation Sans" in the font ymprint registered under that name.
    # (Where it isn't installed, that is the fallback font, with ymprint's usual warning.)
    name, _ = svg_fonts.get_global_font_map().find_font("Liberation Sans")
    assert name == "Liberation Sans"


# ---- _drawing: a drawing from the drawing editor (what _img did for an .svg) ----

def test_the_drawing_block_prints_a_drawing_at_its_true_size(ctx, tmp_path):
    path = _svg(tmp_path, "plan.svg", 100, 50, scale="1:50")
    for ratio in (0.2, 1.0):
        table = convert_blocks("_drawing", {"source": str(path), "width_ratio": ratio}, ctx)[0]
        drawing = table._cellvalues[0][0]
        assert drawing.width == pytest.approx(100 * MM, abs=0.01)
        assert drawing.height == pytest.approx(50 * MM, abs=0.01)


def test_the_drawing_block_sizes_an_unscaled_svg_and_has_its_caption(ctx, tmp_path):
    path = _svg(tmp_path, "sketch.svg", 100, 50, text=True)
    assert _table_width(convert_blocks("_drawing", {"source": str(path), "width_ratio": 0.5}, ctx)) == pytest.approx(50 * MM, abs=0.01)
    rows = _rows(convert_blocks("_drawing", {"source": str(path), "caption": "Figure 1"}, ctx))
    assert len(rows) == 2


def test_the_drawing_block_takes_only_an_svg(ctx, tmp_path):
    from ymprint.errors import BlockError
    with pytest.raises(BlockError, match="For a picture, use _img"):
        convert_blocks("_drawing", {"source": str(REPO_ROOT / "ymprintlogosmall.png")}, ctx)
    with pytest.raises(BlockError, match="drawing for block '_drawing' was not found"):
        convert_blocks("_drawing", {"source": str(tmp_path / "missing.svg")}, ctx)


def test_a_drawing_too_big_for_the_page_is_an_error_in_the_drawing_block(ctx, tmp_path):
    from ymprint.errors import BlockError
    path = _svg(tmp_path, "site.svg", 2000, 1000, scale="1:20")
    with pytest.raises(BlockError, match="larger than the page"):
        convert_blocks("_drawing", {"source": str(path)}, ctx)


def test_liberation_sans_missing_is_drawn_in_helvetica_with_no_warning(ctx, tmp_path, monkeypatch):
    """ymdraw's text font, where the computer hasn't got it: Helvetica has its widths."""
    import warnings
    from reportlab.pdfbase import pdfmetrics
    from ymprint.fonts import FontResolver

    real_find = FontResolver.find
    monkeypatch.setattr(FontResolver, "find", lambda self, name: None if "liberation" in name.lower() else real_find(self, name))
    path = _svg(tmp_path, "dims.svg", 100, 50, scale="1:50", text=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        convert_blocks("_drawing", {"source": str(path)}, ctx)
    assert pdfmetrics.getFont("Liberation Sans").face.name == "Helvetica"
