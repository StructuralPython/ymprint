from __future__ import annotations
from typing import TYPE_CHECKING, Callable
from io import BytesIO
from copy import deepcopy
import pathlib
from PIL import Image as PillowImg

from reportlab.platypus import Table, Image, Paragraph
from . import content_box
from . import blockstyles
from .models import FigureParams

if TYPE_CHECKING:
    from matplotlib.figure import Figure


def figure_svg(fig: "Figure") -> bytes:
    """
    A Figure as SVG: what `_matplotfig` prints and what YmStudio shows for one.
    Text is drawn as outlines ('svg.fonttype': 'path'), so the figure looks the
    same wherever it's drawn, whatever fonts svglib can find; ids and the date
    are fixed, so the same figure gives the same bytes.
    """
    import matplotlib

    buffer = BytesIO()
    with matplotlib.rc_context({"svg.fonttype": "path", "svg.hashsalt": "ymprint"}):
        fig.savefig(buffer, format="svg", transparent=True, metadata={"Date": None})
    return buffer.getvalue()


# More markers (each an SVG <use>) than this, and a figure prints as an image:
# as vector graphics it would be slow to convert and heavy in the PDF.
MAX_VECTOR_MARKERS = 50_000


def vector_problem(svg: bytes) -> str | None:
    """Why a figure's SVG can't print faithfully as vector graphics, or None."""
    if b"<pattern" in svg:
        return "it uses hatching, which can't be drawn as vector graphics in a PDF here"
    markers = svg.count(b"<use")
    if markers > MAX_VECTOR_MARKERS:
        return (f"it has {markers:,} markers, too many to draw as vector graphics "
                "(draw the heavy artists with rasterized=True to keep the rest vector)")
    return None


def figure_drawing(svg: bytes):
    """
    The figure's SVG as a ReportLab drawing, or (None, why) when svglib would
    leave something out. svglib limits <use> expansions to guard against
    hostile files; a figure's SVG is matplotlib's own, so the limits are raised
    to fit its markers.
    """
    import logging

    import svglib.svglib as svglib_module

    uses = svg.count(b"<use")
    skipped: list[str] = []

    class Skips(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.WARNING:
                skipped.append(record.getMessage())

    handler = Skips()
    logger = logging.getLogger("svglib.svglib")
    limits = (svglib_module.MAX_USE_EXPANSIONS, svglib_module.MAX_USE_CLONED_ELEMENTS)
    svglib_module.MAX_USE_EXPANSIONS = max(limits[0], uses + 100)
    svglib_module.MAX_USE_CLONED_ELEMENTS = max(limits[1], (uses + 100) * 20)
    logger.addHandler(handler)
    try:
        drawing = svglib_module.svg2rlg(BytesIO(svg))
    finally:
        logger.removeHandler(handler)
        svglib_module.MAX_USE_EXPANSIONS, svglib_module.MAX_USE_CLONED_ELEMENTS = limits
    if skipped:
        return None, f"drawing it as vector graphics would leave something out ({skipped[0]})"
    if drawing is None or not drawing.width or not drawing.height:
        return None, "it could not be drawn as vector graphics"
    return drawing, None


def convert_matplotfig_block(block_key: str, block_value: FigureParams, context: dict) -> list[Table]:
    """A matplotlib Figure built in a _py block, passed as $var: vector, or a PNG with 'raster'."""
    from ..errors import BlockError

    scale_ratio = block_value.scale_ratio

    caption_textstyle = blockstyles.get_text_styles(blockstyles.block_scale(context)).get('image_caption')
    caption = block_value.caption
    if caption:
        caption = str(caption)
    available_width = content_box(context)['width']
    available_height = content_box(context)['height']
    fig: Figure = block_value.fig
    if not hasattr(fig, "savefig") or not hasattr(fig, "get_size_inches"):
        raise BlockError(
            block_key,
            f"Block {block_key!r}: 'fig' is {type(fig).__name__}, not a matplotlib Figure. "
            "Make one in a _py block (fig = Figure(); ax = fig.subplots()) and pass it as 'fig: $fig'.",
        )
    img_width_inch, img_height_inch = fig.get_size_inches()
    img_width, img_height = img_width_inch * 72, img_height_inch * 72
    aspect = img_height / img_width
    if img_width > available_width * scale_ratio:
        scaled_width = available_width * scale_ratio
        scaled_height = scaled_width * aspect
    elif img_height > available_height * scale_ratio:
        scaled_height = available_height * scale_ratio
        scaled_width = scaled_height / aspect
    else:
        scaled_width = img_width * scale_ratio
        scaled_height = img_height * scale_ratio
    ## Don't change the size of the fig with fig.set_size_inches
    # because it can lead to unexpected
    # results that would be hard to modify within the yaml.
    # Instead, scale the drawing (or the image) and set the table column width.
    figure = None
    if not block_value.raster:
        svg = figure_svg(fig)
        why = vector_problem(svg)
        if why is None:
            figure, why = figure_drawing(svg)
        if figure is None:
            from . import warn_author

            warn_author(context, (
                f"Block {block_key!r}: the figure is printed as an image ({fig.dpi:g} dpi) because {why}. "
                "Add 'raster: true' to the block to print it as an image without this warning."
            ))
    if figure is None:
        fig_buffer = BytesIO()
        fig.savefig(fig_buffer, transparent=True, format='png')
        fig_buffer.seek(0)
        figure = Image(fig_buffer, width=scaled_width, height=scaled_height)
    else:
        fx, fy = scaled_width / figure.width, scaled_height / figure.height
        figure.scale(fx, fy)
        figure.width, figure.height = scaled_width, scaled_height
    caption_para = Paragraph(caption, style=caption_textstyle)
    table_data = [[figure], [caption_para]]
    col_width = scaled_width
    table = Table(table_data, colWidths=[col_width])
    return [table]


convert_matplotfig_block.ym_schema = FigureParams


def get_photo_size(file_path: str | pathlib.Path | BytesIO) -> tuple[float, float]:
    """
    Returns the width and height of the image at 'file_path'.
    """
    img = PillowImg.open(file_path)
    size = img.size
    return size

def get_photo_dpi(file_path: str | pathlib.Path | BytesIO) -> tuple:
    """
    Returns the dpi of an image.
    """
    img = PillowImg.open(file_path)
    return img.info.get('dpi', (150.**0.5, 150.**0.5))
