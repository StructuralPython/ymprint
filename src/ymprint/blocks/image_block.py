import html
import io
import json
import pathlib
import re
from PIL import Image as PillowImg
from reportlab.platypus import Image, Table, Paragraph
from . import content_box
from . import blockstyles
from ..errors import BlockError
from .models import DrawingParams, ImageParams


# A URL scheme such as "https:" or "mailto:". One letter is a Windows drive ("C:").
_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]+:")


def _linked(flowable, link: str, kind: str):
    """Wraps 'flowable' (an SVG drawing) so that clicking it opens 'link'."""
    draw = flowable.drawOn

    def drawOn(canv, x, y, _sW=0):
        draw(canv, x, y, _sW)
        rect = (x, y, x + flowable.width, y + flowable.height)
        if kind == "URI":
            canv.linkURL(link, rect, relative=0)
        else:
            _link_launch(canv, link, rect)
    flowable.drawOn = drawOn
    return flowable


class LinkedImage(Image):
    """
    An image that is also a link. 'kind' is "URI" (open the URL 'link') or
    "Launch" (open the local file at path 'link'), as returned by resolve_link.
    """

    def __init__(self, filename, width=None, height=None, *, link: str,
                 kind: str = "URI", **kwargs):
        super().__init__(filename, width=width, height=height, **kwargs)
        self.link = link
        self.kind = kind

    def draw(self):
        super().draw()
        x = getattr(self, '_offs_x', 0)
        y = getattr(self, '_offs_y', 0)
        rect = (x, y, x + self.drawWidth, y + self.drawHeight)
        if self.kind == "URI":
            self.canv.linkURL(self.link, rect, relative=1)
        else:
            _link_launch(self.canv, self.link, rect)


def _link_launch(canv, path: str, rect: tuple) -> None:
    """
    Adds a link that opens the local file 'path'. ReportLab's linkURL only makes
    URI and GoToR links; a Launch action is the PDF way to open a file, and keeps
    the path as written (a file: URL would need spaces percent-encoded).
    """
    from reportlab.pdfbase.pdfdoc import PDFArray, PDFDictionary, PDFName, PDFString
    from reportlab.pdfgen.canvas import _annFormat

    action = PDFDictionary()
    action["Type"] = PDFName("Action")
    action["S"] = PDFName("Launch")
    action["F"] = PDFString(path)
    ann = PDFDictionary()
    ann["Type"] = PDFName("Annot")
    ann["Subtype"] = PDFName("Link")
    ann["Rect"] = PDFArray(canv._absRect(rect, 1))
    ann["A"] = action
    _annFormat(ann, None, 0, None)
    canv._addAnnotation(ann)


def resolve_link(link: str, base_dir: pathlib.Path) -> tuple[str, str]:
    """
    Returns (kind, target) for an image's 'link'. A URL (https:, mailto:, file:,
    ...) is ("URI", link) as written. Anything else is a file path, relative to
    'base_dir' (the document's folder) unless absolute: ("Launch", absolute path
    with forward slashes). The file doesn't have to exist when the document is
    rendered: a video may only be on the computer the slides are presented from.
    """
    if _URL_SCHEME.match(link):
        return "URI", link
    path = pathlib.Path(link).expanduser()
    if not path.is_absolute():
        path = pathlib.Path(base_dir) / path
    return "Launch", path.resolve().as_posix()


def convert_image_block(block_key: str, block_value: ImageParams, context: dict) -> list[Table]:
    """An image (PNG, JPEG, ...) with an optional caption. (An .svg drawing still works,
    as before _drawing; its namespace too.)"""
    key = block_key
    # `scale_ratio` (for width_ratio) and `src` (for source) are deprecated aliases,
    # accepted by the model so existing documents keep working.
    scale_ratio = block_value.width_ratio
    source = block_value.source
    image_path = pathlib.Path(context['base_dir']) / pathlib.Path(source)
    if 'data' in context:
        # Recorded even when missing, so live mode re-renders once it exists.
        context['data'].record_file(image_path)
    if not image_path.exists():
        raise FileNotFoundError(
            f"The image file for block '{key}' was not found: {str(image_path)}"
        )
    caption_textstyle = blockstyles.get_text_styles(blockstyles.block_scale(context)).get('image_caption')
    # Caption is optional: when absent/empty, no caption row is rendered.
    caption = block_value.caption
    if caption:
        caption = str(caption)
    available_width = content_box(context)['width']
    available_height = content_box(context)['height']
    if block_value.namespace:
        context['vars'][block_value.namespace] = _drawing_geometry(key, image_path)
    if image_path.suffix.lower() == ".svg":
        flowable, scaled_width = svg_flowable(
            key, image_path, available_width, available_height, scale_ratio, block_value, context)
        table_data = [[flowable]]
        if caption:
            table_data.append([Paragraph(caption, style=caption_textstyle)])
        return [Table(table_data, colWidths=[scaled_width])]
    img_width, img_height = get_photo_size(image_path)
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
    link = block_value.link
    if link is None:
        image_flowable = Image(str(image_path), width=scaled_width, height=scaled_height)
    elif isinstance(link, str) and link.strip():
        kind, target = resolve_link(link.strip(), context['base_dir'])
        image_flowable = LinkedImage(
            str(image_path), width=scaled_width, height=scaled_height,
            link=target, kind=kind,
        )
    else:
        raise BlockError(
            key,
            f"Block {key!r} has 'link: {link!r}'. Give a URL or a file path, "
            "e.g. 'link: https://example.com' or 'link: videos/demo.mp4'.",
        )
    table_data = [[image_flowable]]
    if caption:
        table_data.append([Paragraph(caption, style=caption_textstyle)])
    col_width = scaled_width
    table = Table(table_data, colWidths=[col_width])
    return [table]


convert_image_block.ym_schema = ImageParams


def convert_drawing_block(block_key: str, block_value: DrawingParams, context: dict) -> list[Table]:
    """A drawing from YmStudio's drawing editor (an .svg), printed to scale."""
    key = block_key
    image_path = pathlib.Path(context['base_dir']) / pathlib.Path(block_value.source)
    if 'data' in context:
        context['data'].record_file(image_path)
    if image_path.suffix.lower() != ".svg":
        raise BlockError(
            key,
            f"Block {key!r} is for a drawing from the drawing editor (an .svg); "
            f"{image_path.name} isn't one. For a picture, use _img.",
        )
    if not image_path.exists():
        raise FileNotFoundError(f"The drawing for block '{key}' was not found: {str(image_path)}")
    if block_value.namespace:
        context['vars'][block_value.namespace] = _drawing_geometry(key, image_path)
    if block_value.export:
        _export_markup(key, image_path, str(block_value.export), context)
    box = content_box(context)
    flowable, scaled_width = svg_flowable(
        key, image_path, box['width'], box['height'], block_value.width_ratio, block_value, context)
    table_data = [[flowable]]
    if block_value.caption:
        caption_textstyle = blockstyles.get_text_styles(blockstyles.block_scale(context)).get('image_caption')
        table_data.append([Paragraph(str(block_value.caption), style=caption_textstyle)])
    return [Table(table_data, colWidths=[scaled_width])]


convert_drawing_block.ym_schema = DrawingParams


def _export_markup(key: str, image_path: pathlib.Path, name: str, context: dict) -> None:
    """
    `export`: in `ym build`, the drawing as a PDF of annotations, written to the
    build folder (drawing_markup.py). Other renders (convert, live) skip it.
    """
    from ..data_sources import resolve_build_dir
    from ..drawing_markup import MarkupError, export_markup

    target = pathlib.PurePath(name.strip())
    if not name.strip() or target.is_absolute() or ".." in target.parts:
        raise BlockError(key, f"'export: {name}' must be a file name in the build folder, e.g. 'export: plan-markup.pdf'.")
    if target.suffix.lower() != ".pdf":
        raise BlockError(key, f"'export: {name}' must name a PDF, e.g. 'export: {target.stem or 'markup'}.pdf'.")
    event = context.get("render_event")
    if event is None or event.mode != "build":
        return
    root = pathlib.Path(event.project_root or context["base_dir"])
    out = resolve_build_dir(event.config_paths, root) / target
    try:
        export_markup(image_path, out)
    except MarkupError as exc:
        raise BlockError(key, f"The drawing can't be exported as markup: {exc}") from exc
    event.written.append(out)


def _drawing_geometry(key: str, image_path: pathlib.Path):
    """A drawing's geometry for its namespace, or an error that says what to do."""
    from ..drawing_geometry import NoGeometry, drawing_geometry

    if image_path.suffix.lower() != ".svg":
        raise BlockError(key, f"'namespace' needs a drawing from the drawing editor (an .svg); {image_path.name} isn't one.")
    try:
        import shapely  # noqa: F401
    except ImportError as exc:
        raise BlockError(key, "'namespace' builds shapely geometry: install shapely (pip install \"ymprint[drawings]\").") from exc
    try:
        return drawing_geometry(image_path)
    except NoGeometry as exc:
        raise BlockError(key, f"No geometry for 'namespace' in {image_path.name}: {exc}.") from exc


def svg_flowable(key, image_path, available_width, available_height, scale_ratio, block_value, context):
    """
    An SVG image as vector graphics, and its width. A drawing with a scale (made
    in YmStudio's drawing editor: `data-ymdraw-scale` on the <svg>) prints at its
    true size, so its dimensions measure right on paper: `width_ratio` doesn't
    resize it, and one too big for the page is an error. Any other SVG is sized
    like a raster image.
    """
    from reportlab.graphics.shapes import Drawing
    from svglib.svglib import svg2rlg

    text = image_path.read_text(encoding="utf-8", errors="replace")
    scale = re.search(r'<svg\b[^>]*\bdata-ymdraw-scale="([^"]+)"', text)
    underlay = _underlay(key, text, image_path, context)
    _svg_fonts(text, context)
    if underlay is None:
        drawing = svg2rlg(str(image_path))
    else:
        # The editor's picture of the sheet is for viewers; the PDF gets the sheet itself.
        drawing = svg2rlg(io.BytesIO(_UNDERLAY_IMAGE.sub("", text).encode("utf-8")))
    if drawing is None or not drawing.width or not drawing.height:
        raise BlockError(key, f"Block {key!r}: the SVG file {str(image_path)!r} could not be read.")
    width, height = drawing.width, drawing.height
    if underlay is not None:
        # At the sheet's own size when it fits; else smaller, so it fits (the sheet's scale is the architect's).
        factor = min(1.0, available_width / width, available_height / height)
    elif scale:
        if width > available_width + 0.5 or height > available_height + 0.5:
            raise BlockError(
                key,
                f"Block {key!r}: the drawing {image_path.name!r} is drawn at {scale.group(1)} and is "
                f"{width / 72 * 25.4:.0f} × {height / 72 * 25.4:.0f} mm on paper, larger than the "
                f"page's {available_width / 72 * 25.4:.0f} × {available_height / 72 * 25.4:.0f} mm. "
                "A drawing with a scale prints at its true size: choose a smaller scale for it in the "
                "drawing editor, or make the page larger.",
            )
        factor = 1.0
    else:
        factor = scale_ratio
        if width * factor > available_width * scale_ratio:
            factor = available_width * scale_ratio / width
        if height * factor > available_height * scale_ratio:
            factor = available_height * scale_ratio / height
    if factor != 1.0:
        drawing.scale(factor, factor)
        drawing.width, drawing.height = width * factor, height * factor
    if underlay is not None:
        drawing = _underlaid(drawing, underlay, context)
    link = getattr(block_value, "link", None)  # _img's; _drawing has none
    if link is not None:
        if not (isinstance(link, str) and link.strip()):
            raise BlockError(
                key,
                f"Block {key!r} has 'link: {link!r}'. Give a URL or a file path, "
                "e.g. 'link: https://example.com' or 'link: videos/demo.mp4'.",
            )
        kind, target = resolve_link(link.strip(), context['base_dir'])
        drawing = _linked(drawing, target, kind)
    return drawing, drawing.width


_UNDERLAY = re.compile(r'<svg\b[^>]*\bdata-ymdraw-underlay="([^"]*)"')
_UNDERLAY_IMAGE = re.compile(r'<image\b[^>]*\bdata-ymdraw-underlay-image\b[^>]*?(?:/>|>\s*</image>)')


def _underlay(key: str, text: str, image_path: pathlib.Path, context: dict):
    """
    The PDF page under a drawing (`data-ymdraw-underlay` on its <svg>: {"pdf",
    "page", "view"}, the PDF's path relative to the drawing), or None.
    """
    from ..pdf_underlay import Underlay, UnderlayError, open_pdf

    m = _UNDERLAY.search(text)
    if not m:
        return None
    try:
        spec = json.loads(html.unescape(m.group(1)))
        pdf = (image_path.parent / str(spec["pdf"])).resolve()
        page = spec["page"]
        view = tuple(float(v) for v in spec["view"])
        if not isinstance(page, int) or len(view) != 4 or view[2] <= view[0] or view[3] <= view[1]:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise BlockError(key, f"The drawing {image_path.name!r} names a PDF under it, but not in a form ymprint reads. "
                              "Open it in the drawing editor and choose the PDF again.")
    if 'data' in context:
        context['data'].record_file(pdf)
    if not pdf.is_file():
        raise BlockError(key, f"The drawing {image_path.name!r} is drawn over {spec['pdf']!r}, page {page}, "
                              f"which isn't there ({pdf}). Put the PDF back, or open the drawing and choose it again.")
    try:
        doc = open_pdf(pdf)
        if not 1 <= page <= doc.page_count:
            raise UnderlayError(f"{pdf.name} has no page {page}: its pages are 1 to {doc.page_count}")
    except UnderlayError as exc:
        raise BlockError(key, f"The drawing {image_path.name!r} is drawn over a PDF page that can't be used: {exc}.")
    return Underlay(pdf=pdf, page=page, view=view)


def _underlaid(drawing, underlay, context: dict):
    """
    'drawing' as a flowable that records where it lands, so its PDF page is
    placed under it once the document is built (pdf_postprocessing.overlay_pdf_background).
    """
    from dataclasses import replace
    from reportlab.platypus import Flowable

    placed = context.setdefault('underlays', {})

    class Underlaid(Flowable):
        def __init__(self):
            super().__init__()
            self.width, self.height = drawing.width, drawing.height

        def wrap(self, aW, aH):
            return self.width, self.height

        def draw(self):
            canv = self.canv
            drawing.drawOn(canv, 0, 0)
            x0, y0 = canv.absolutePosition(0, 0)
            x1, y1 = canv.absolutePosition(self.width, self.height)
            # Points from the page's bottom-left; the page height turns them over later.
            placed[id(self)] = replace(underlay, page_index=canv.getPageNumber() - 1,
                                       rect=(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))

    return Underlaid()


_FONT_FAMILY = re.compile(r'font-family="([^"]+)"')


def _svg_fonts(text: str, context: dict) -> None:
    """
    svglib draws text in fonts it knows by name: tell it, for each font family
    the SVG names first (e.g. "Liberation Sans"), the font ymprint registered for
    it, found the way a document's own fonts are found (falling back with a warning).
    """
    from svglib import fonts as svg_fonts
    from ..fonts import FontResolver, ensure_font, register_standard_alias

    resolver = (context or {}).get("fonts") or FontResolver()
    for families in set(_FONT_FAMILY.findall(text)):
        name = families.split(",")[0].strip().strip("'\"")
        if not name or name.lower() in ("sans-serif", "serif", "monospace"):
            continue
        twin = METRIC_TWINS.get(name.lower())
        if twin and resolver.find(name) is None:
            # Not here, but a standard PDF font has its very widths: text fits as drawn.
            register_standard_alias(name, twin)
        else:
            ensure_font(name, context, where="an SVG image's text")  # registered under 'name'
        svg_fonts.register_font(name, rlgFontName=name)


# Fonts with the same character widths as a standard PDF font (the Liberation
# fonts were made to match Arial, Times New Roman and Courier New). ymdraw writes
# a drawing's text in Liberation Sans, which few computers have.
METRIC_TWINS = {
    "liberation sans": "helvetica", "arial": "helvetica", "arimo": "helvetica",
    "liberation serif": "times-roman", "times new roman": "times-roman", "tinos": "times-roman",
    "liberation mono": "courier", "courier new": "courier", "cousine": "courier",
}


def get_photo_size(file_path: str | pathlib.Path) -> tuple[float, float]:
    """
    Returns the width and height of the image at 'file_path'.
    """
    img = PillowImg.open(file_path)
    size = img.size
    img.close()
    return size

def get_photo_dpi(file_path: str | pathlib.Path) -> tuple:
    """
    Returns the dpi of an image.
    """
    img = PillowImg.open(file_path)
    return img.info.get('dpi', (150.**0.5, 150.**0.5))
