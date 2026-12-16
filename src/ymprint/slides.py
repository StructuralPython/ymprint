"""
Slide mode: renders a top-level section as one slide whose content is placed into
the named frames of a slide layout (see design/slides.md).
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from reportlab.platypus import Flowable, KeepInFrame, NextPageTemplate, PageBreak
from reportlab.platypus.doctemplate import LayoutError
from reportlab.platypus.doctemplate import ActionFlowable
from reportlab.platypus.flowables import KeepTogether

from .content_checks import check_for_paragraph
from .exceptions import YMPrintSyntaxException
from .outline import mark_outline

# `_slide` (per-slide settings) and `_frame` (route content to a frame) are structural
# directives, not registered blocks. A trailing `_suffix` is allowed for uniqueness
# within a mapping, consistent with other block codes.
# context key: the page template of the deck's first slide, which the document
# starts on.
FIRST_TEMPLATE_KEY = "first_page_template"

SLIDE_DIRECTIVE_PATTERN = re.compile(r"^_(slide|frame)(?:_|$)")

# context key: the slide being built, which `_frame` lines anywhere in its content
# switch the frame of (see `route_directive`).
SLIDE_ROUTER_KEY = "slide_router"

SLIDE_SETTINGS = ("layout", "template")


def _extract_slide_directive(k, v):
    """
    Returns (kind, value) when this element is a `_slide`/`_frame` directive, else
    None. Handles both the mapping-key form (`_frame: right`) and the single-key
    list-item form (`- _frame: right`).
    """
    key = value = None
    if isinstance(k, str) and SLIDE_DIRECTIVE_PATTERN.match(k):
        key, value = k, v
    elif k is None and isinstance(v, dict) and len(v) == 1:
        (only_key, only_value), = v.items()
        if isinstance(only_key, str) and SLIDE_DIRECTIVE_PATTERN.match(only_key):
            key, value = only_key, only_value
    if key is None:
        return None
    return SLIDE_DIRECTIVE_PATTERN.match(key).group(1), value


def _misplaced_directive_message(kind: str, context: dict) -> str:
    doctemplate = context["doctemplate"]["ymprint"]
    if not getattr(doctemplate, "slides", False):
        return (
            f"`_{kind}` only works in slide mode. Add `slides: true` under `_doc` "
            f"to make each top-level heading a slide."
        )
    if kind == "slide":
        return "`_slide` must be the first item of a slide's content."
    return "`_frame` only works in a slide's content, under its heading."


class FrameSwitch(Flowable):
    """
    Where a `_frame` line was in a slide's content. Nothing to draw: the slide's
    flowables are cut into frames here (see `_cut`).
    """

    def __init__(self, name: str):
        super().__init__()
        self.name = name

    def wrap(self, availWidth, availHeight):
        return 0, 0

    def draw(self):
        pass


class _SlideRouter:
    """
    The frames of the slide being built. A `_frame` line, at any depth of the
    slide's content, makes what follows size itself to that frame.
    """

    def __init__(self, title, layout_name: str, boxes: dict, context: dict):
        self.title = title
        self.layout_name = layout_name
        self.boxes = boxes
        self.context = context

    def switch(self, name) -> FrameSwitch:
        if name not in self.boxes:
            raise YMPrintSyntaxException(
                f"Frame {name!r} not found in layout {self.layout_name!r} on slide "
                f"{self.title!r}. Available frames: {list(self.boxes)}"
            )
        x, y, width, height = self.boxes[name]
        self.context["frames"]["current"] = {"anchor": [x, y], "width": width, "height": height}
        return FrameSwitch(name)


def route_directive(kind: str, value, context: dict) -> FrameSwitch:
    """
    Handles a `_slide`/`_frame` line met while building content: a `_frame` inside a
    slide switches its frame there, however deeply it is nested (in a sub-section,
    or a partial included in the slide). `_frame` is not scoped like `_textstyle`:
    what follows goes to the frame until the next `_frame`, also after the
    sub-section it was written in ends.
    """
    router = context.get(SLIDE_ROUTER_KEY)
    if router is None:
        raise YMPrintSyntaxException(_misplaced_directive_message(kind, context))
    if kind == "slide":
        raise YMPrintSyntaxException(f"`_slide` must be the first item of slide {router.title!r}.")
    return router.switch(value)


def _cut(flowables: list, first: str) -> dict[str, list]:
    """
    Returns the slide's flowables by frame, cut at its `_frame` lines: what comes
    before any goes to 'first'. A heading kept with what follows (KeepTogether) can
    be cut too, so a heading may sit in one frame and its content in another.
    """
    shares: dict[str, list] = {}
    current = first

    def walk(items):
        nonlocal current
        for flowable in items:
            if isinstance(flowable, FrameSwitch):
                current = flowable.name
            elif isinstance(flowable, KeepTogether) and _has_switch(flowable._content):
                walk(flowable._content)
            else:
                shares.setdefault(current, []).append(flowable)

    walk(flowables)
    return shares


def _has_switch(items) -> bool:
    return any(
        isinstance(f, FrameSwitch) or (isinstance(f, KeepTogether) and _has_switch(f._content))
        for f in items
    )


@dataclass
class SlideFrame:
    name: str
    x: float
    y: float
    width: float
    height: float
    valign: str
    overflow: str
    flowables: list = field(default_factory=list)


def slide_map(context: dict) -> dict:
    """
    The render's account of its slides, kept on the render event (`event.slides`)
    so an editor can show them: the layouts the deck can use, and for each slide
    drawn so far its page and frames.

        {"layouts": {name: {"frames": [{"name", "box", "fraction", "valign", "overflow"}]}},
         "pages": [{"slide", "page", "title", "layout", "template", "size",
                    "frames": [{"name", "box", "scale", "filled"}]}]}

    A layout frame's "box" is as written ([left, top, width, height]: fractions of
    the content box, or points above 1); "fraction" is the same box as fractions of
    the first template's content box. A drawn frame's "box" is in points from the
    page's top-left corner; "scale" is below 1 when its content was shrunk to fit.
    """
    event = context.get("render_event")
    if event is None:
        return {"layouts": {}, "pages": []}
    if event.slides is None:
        doctemplate = context["doctemplate"]["ymprint"]
        first = context["frames"][doctemplate.template_names[0]]
        width, height = first["width"], first["height"]
        layouts = {}
        for name, frames in doctemplate.all_layouts.items():
            out = []
            for frame_name, frame in frames.items():
                x, y, w, h = frame.resolve(width, height)
                out.append({
                    "name": frame_name,
                    "box": [float(v) for v in frame.box],
                    "fraction": [round(x / width, 4), round((height - y - h) / height, 4),
                                 round(w / width, 4), round(h / height, 4)],
                    "valign": frame.valign,
                    "overflow": frame.overflow,
                })
            layouts[name] = {"frames": out}
        event.slides = {"layouts": layouts, "pages": []}
    return event.slides


class SlideFlowable(Flowable):
    """
    Fills a page's content box and draws each frame's flowables at the frame's
    position. Each frame's content is fitted with KeepInFrame using the frame's
    overflow mode.
    """

    def __init__(self, title: str, width: float, height: float, frames: list[SlideFrame],
                 record: Optional[dict] = None):
        super().__init__()
        self.title = title
        self.width = width
        self.height = height
        self.frames = frames
        self._placed = []
        # This slide's entry in the render's slide map, completed when it is drawn.
        self.record = record

    def wrap(self, availWidth, availHeight):
        self._placed = []
        for frame in self.frames:
            if not frame.flowables:
                continue
            fitted = KeepInFrame(
                frame.width, frame.height, frame.flowables,
                mode=frame.overflow, name=frame.name,
            )
            try:
                _, fitted_height = fitted.wrapOn(self.canv, frame.width, frame.height)
            except LayoutError as exc:
                raise YMPrintSyntaxException(
                    f"The content of frame {frame.name!r} on slide {self.title!r} does "
                    f"not fit (overflow: {frame.overflow}). Trim the content, enlarge "
                    f"the frame, or set the frame's overflow to 'shrink'."
                ) from exc
            self._placed.append((frame, fitted, min(fitted_height, frame.height)))
        return self.width, self.height

    def draw(self):
        for frame, fitted, fitted_height in self._placed:
            slack = frame.height - fitted_height
            offset = {"top": slack, "middle": slack / 2, "bottom": 0}[frame.valign]
            fitted.drawOn(self.canv, frame.x, frame.y + offset)
        if self.record is not None:
            self._record_page()

    def _record_page(self):
        """Where this slide and its frames landed, in points from the page's top-left."""
        canv = self.canv
        _, _, _, _, origin_x, origin_y = canv._currentMatrix
        page_width, page_height = canv._pagesize
        # KeepInFrame keeps how much it shrank as a divisor (2 draws at half size).
        scales = {frame.name: 1 / max(float(getattr(fitted, "_scale", 1.0) or 1.0), 1.0)
                  for frame, fitted, _ in self._placed}
        self.record.update(
            page=canv.getPageNumber(),
            size=[round(page_width, 2), round(page_height, 2)],
            frames=[
                {
                    "name": frame.name,
                    "box": [round(origin_x + frame.x, 2),
                            round(page_height - (origin_y + frame.y + frame.height), 2),
                            round(frame.width, 2), round(frame.height, 2)],
                    "scale": round(float(scales.get(frame.name, 1.0)), 4),
                    "filled": frame.name in scales,
                }
                for frame in self.frames
            ],
        )


def _items_of(value) -> tuple[list[tuple], bool]:
    """
    Returns the slide content as (key, value) pairs (key is None for list items) and
    whether it was written as a mapping.
    """
    if isinstance(value, dict):
        return list(value.items()), True
    if isinstance(value, list):
        return [(None, elem) for elem in value], False
    if value is None:
        return [], False
    return [(None, value)], False


def _rebuild(items: list[tuple], is_mapping: bool):
    """Inverse of _items_of for one frame's share of the content."""
    if is_mapping:
        return {k: v for k, v in items}
    return [v for _, v in items]


def _parse_slide_settings(value, title) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        return {"layout": value}
    if isinstance(value, dict):
        unknown = [key for key in value if key not in SLIDE_SETTINGS]
        if unknown:
            raise YMPrintSyntaxException(
                f"Unknown `_slide` setting(s) {unknown} on slide {title!r}. "
                f"Available settings: {list(SLIDE_SETTINGS)}"
            )
        return dict(value)
    raise YMPrintSyntaxException(
        f"`_slide` on slide {title!r} takes a layout name or a mapping of settings. "
        f"Got: {value!r}"
    )


def _frame_context(context: dict, x: float, y: float, width: float, height: float) -> dict:
    """A copy of 'context' whose current content box is the given frame."""
    frames = dict(context["frames"])
    frames["current"] = {"anchor": [x, y], "width": width, "height": height}
    return {**context, "frames": frames}


def _frame_flowables(flowables: list, title) -> list:
    """
    Returns 'flowables' made drawable inside a frame. KeepTogether is a page-flow
    instruction with nothing to draw, so its content is unwrapped. Page breaks are
    dropped (every slide is already its own page); other page-flow actions such as
    template switches have no meaning inside a slide.
    """
    drawable = []
    for flowable in flowables:
        if isinstance(flowable, KeepTogether):
            drawable.extend(_frame_flowables(flowable._content, title))
        elif isinstance(flowable, PageBreak):
            continue
        elif isinstance(flowable, ActionFlowable):
            raise YMPrintSyntaxException(
                f"Slide {title!r} switches page template inside its content. Each "
                f"slide is its own page: choose its template with "
                f"`_slide: {{template: <name>}}` instead."
            )
        else:
            drawable.append(flowable)
    return drawable


def build_slide(title, value, context: dict, current_style: str, first: bool = False) -> list:
    """
    Returns the flowables for one slide: the section 'title' and its content 'value',
    placed into the frames of the slide's layout. Every slide but the 'first' starts
    with a page break onto the slide's page template.
    """
    from .story_builder import _extract_textstyle, _resolve_style, build_content
    from .content_converters import convert_paragraph

    doctemplate = context["doctemplate"]["ymprint"]
    items, is_mapping = _items_of(value)

    # Leading `_slide` / `_textstyle` items configure the whole slide.
    settings = {}
    slide_style = current_style
    start = 0
    for k, v in items:
        style_name = _extract_textstyle(k, v)
        directive = _extract_slide_directive(k, v)
        if style_name is not None:
            slide_style = _resolve_style(style_name, context)
        elif directive is not None and directive[0] == "slide":
            settings = _parse_slide_settings(directive[1], title)
        else:
            break
        start += 1

    layout_name = settings.get("layout") or "default"
    try:
        layout = doctemplate.get_layout(layout_name)
    except ValueError as exc:
        raise YMPrintSyntaxException(f"Slide {title!r}: {exc}") from exc

    frame_names = list(layout)
    content_frames = [name for name in frame_names if name != "title"] or frame_names
    title_frame = "title" if "title" in layout else content_frames[0]

    # A slide's template applies to that slide only; otherwise the deck's first
    # (starting) template is used.
    starting_template = doctemplate.template_names[0]
    try:
        template_name = doctemplate.resolve_template_id(settings.get("template", starting_template))
    except ValueError as exc:
        raise YMPrintSyntaxException(f"Slide {title!r}: {exc}") from exc
    if first:
        # The document starts on the first slide's template (see render.py), so a
        # deck can open on a cover template without listing it first.
        context[FIRST_TEMPLATE_KEY] = template_name
    box_width = context["frames"][template_name]["width"]
    box_height = context["frames"][template_name]["height"]

    boxes = {name: layout[name].resolve(box_width, box_height) for name in frame_names}

    outline_title = str(title)
    title_flowables = []
    if check_for_paragraph(title, context):
        title_flowables = convert_paragraph(
            title, _frame_context(context, *boxes[title_frame]), "h1", slide_style
        )
        if title_flowables:
            # The rendered title: variables filled in, markup removed.
            outline_title = title_flowables[0].getPlainText()

    # The content is built once, in order, starting in the first content frame. A
    # `_frame` line anywhere in it switches the frame that what follows sizes itself
    # to, and leaves a marker the built flowables are cut at.
    content_context = _frame_context(context, *boxes[content_frames[0]])
    content_context[SLIDE_ROUTER_KEY] = _SlideRouter(title, layout_name, boxes, content_context)
    content = items[start:]
    built = build_content(_rebuild(content, is_mapping), content_context, 2, slide_style) if content else []
    shares = _cut(built, content_frames[0])

    frames = []
    for name in frame_names:
        frame_config = layout[name]
        x, y, width, height = boxes[name]
        flowables = list(title_flowables) if name == title_frame else []
        flowables.extend(shares.get(name, []))
        frames.append(
            SlideFrame(
                name=name, x=x, y=y, width=width, height=height,
                valign=frame_config.valign, overflow=frame_config.overflow,
                flowables=_frame_flowables(flowables, title),
            )
        )
    pages = slide_map(context)["pages"]
    record = {"slide": len(pages) + 1, "page": None, "title": outline_title,
              "layout": layout_name, "template": template_name, "size": None, "frames": []}
    pages.append(record)
    slide = SlideFlowable(str(title), box_width, box_height, frames, record=record)
    # Each slide is one bookmark, named by its title. Headings inside the slide's
    # frames are drawn by the slide, so they are not bookmarked.
    mark_outline(slide, 1, title=outline_title)
    if first:
        return [slide]
    return [NextPageTemplate(template_name), PageBreak(), slide]
