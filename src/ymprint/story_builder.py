from contextlib import contextmanager


from .content_checks import (
    check_for_paragraph,
    check_for_tables,
    check_for_variable,
)
from .content_converters import (
    convert_paragraph,
    convert_table,
    frame_rows,
    computed_list_items,
    is_table_data,
    looks_like_a_frame,
    convert_ul,
    convert_ol,
)
from .exceptions import YMPrintSyntaxException
from .outline import heading_style_name, mark_outline
from .includes import build_include, extract_include
from .conditionals import build_conditional, extract_conditional
from .blocks import convert_blocks, get_variable_name, warn_author
from .variables import VariableError, is_reference, resolve
from .blocks.registry import RESERVED_CODES, parse_block_key
from .slides import build_slide, _extract_slide_directive, route_directive

TEXTSTYLE_BLOCK = "_textstyle"
# The number of slides built so far in this render (slide mode).
SLIDE_COUNT_KEY = "slide_count"

# Explicit list constructs. These are intercepted structurally in build_story
# (not registered blocks): a bare YAML list is a sequence of content items, while
# bullets/numbers are opt-in via these codes. A trailing `_id` is allowed for
# uniqueness within a mapping, consistent with other block codes.
LIST_BLOCK_CODES = {"_ul": "ul", "_ol": "ol"}


def _list_kind(key):
    parsed = parse_block_key(key)
    return LIST_BLOCK_CODES.get(parsed[0]) if parsed is not None else None


def _extract_textstyle(k, v):
    """
    Returns the style name if this element is a `_textstyle` switch, else None.
    Handles both the mapping-key form (`_textstyle: name`) and the single-key
    list-item form (`- _textstyle: name`).
    """
    if k == TEXTSTYLE_BLOCK:
        return v
    if k is None and isinstance(v, dict) and list(v.keys()) == [TEXTSTYLE_BLOCK]:
        return v[TEXTSTYLE_BLOCK]
    return None


def _resolve_style(style_name, context: dict) -> str:
    families = context["styles"].get("families", {})
    if style_name in families:
        return style_name
    raise YMPrintSyntaxException(
        f"Text style {style_name!r} not found. Available styles: {list(families.keys())}"
    )


def _extract_list_block(k, v):
    """
    Returns (kind, items) when this element is a `_ul`/`_ol` construct, else None.
    Handles both the heading-value form (`_ul: [...]`) and the single-key list-item
    form (`- _ul: [...]`).
    """
    kind = _list_kind(k)
    if kind is not None:
        return kind, v
    if k is None and isinstance(v, dict) and len(v) == 1:
        (only_key, only_value), = v.items()
        kind = _list_kind(only_key)
        if kind is not None:
            return kind, only_value
    return None


def _leading_textstyle(value, context: dict):
    """
    If `value`'s leading content item(s) are `_textstyle` switches, returns the
    style name they select (the last one in the leading run), else None.

    This lets a section heading adopt a text style assigned at the top of its own
    content — writing `_textstyle` as the first item under a heading restyles the
    whole section, heading included.
    """
    if isinstance(value, dict):
        items = list(value.items())
    elif isinstance(value, list):
        items = [(None, elem) for elem in value]
    else:
        return None
    resolved = None
    for k, v in items:
        style_name = _extract_textstyle(k, v)
        if style_name is None:
            break
        resolved = _resolve_style(style_name, context)
    return resolved


def _slide_mode(context: dict) -> bool:
    doctemplate = context.get("doctemplate", {}).get("ymprint")
    return bool(getattr(doctemplate, "slides", False))


def build_story(
    source_data: dict | list,
    context: dict,
    level: int = 1,
    current_style: str = "default",
    top: bool = True,
) -> list:
    """
    Returns a list of Flowables generated from 'source_data' and 'context'.

    'level' is the heading level a key in this frame becomes. Only a heading adds
    a level: its content is built at 'level' + 1, while lists and mappings without
    headings pass 'level' through, so a heading's level is the number of headings
    above it plus one. Levels past MAX_HEADING_LEVEL render as h6.

    'current_style' is the active text style family for this frame. It is a plain
    parameter (not shared state): a `_textstyle` switch updates it for the rest of
    this frame's siblings and is inherited by descendant frames, then reverts
    automatically when the frame returns.

    'top' is True for the document's root frame only (and for a partial included
    there); nested frames pass False.
    """
    story = []
    if isinstance(source_data, dict):
        source_iter = source_data.items()
    elif isinstance(source_data, list):
        source_iter = iter(source_data)
    registered_blocks = context["blocks"]
    # In slide mode each top-level heading is one slide on its own page.
    slides_at_this_level = top and _slide_mode(context)

    for elem in source_iter:
        if isinstance(elem, tuple):
            k, v = elem
        else:
            k = None
            v = elem

        # Intercept a text-style switch before any other dispatch. It changes parse
        # state (the active family) rather than producing a flowable.
        style_name = _extract_textstyle(k, v)
        if style_name is not None:
            current_style = _resolve_style(style_name, context)
            continue

        # A `_frame` line in a slide's content, at any depth, switches the slide's
        # frame here (`_slide`, read by the slide builder first, is an error here).
        directive = _extract_slide_directive(k, v)
        if directive is not None:
            story.append(route_directive(*directive, context))
            continue

        # A partial document, built here as if it were written in place.
        include = extract_include(k, v)
        if include is not None:
            story.extend(build_include(*include, context, level, current_style, top))
            continue

        # Content shown only when its condition holds, built as if written in place.
        conditional = extract_conditional(k, v)
        if conditional is not None:
            story.extend(build_conditional(*conditional, context, level, current_style, top))
            continue

        # Explicit unordered / ordered lists are structural, intercepted before any
        # heading or block dispatch. They honour the active text style.
        list_block = _extract_list_block(k, v)
        if list_block is not None:
            kind, items = list_block
            items = list_items(kind, items, context)
            if kind == "ul":
                story.extend(convert_ul(items, context, current_style=current_style))
            else:
                story.extend(convert_ol(items, context, current_style=current_style))
            continue

        if k is None:
            # A list item: its content (paragraph, sub-section, table) sits at this
            # frame's level, so it doesn't add one.
            story.extend(build_content(v, context, level, current_style))
            continue

        parsed = parse_block_key(k)
        if parsed is not None and parsed[0] in registered_blocks:
            # Blocks learn where they sit (see `section(context)`), e.g. to place
            # their own headings below the current one.
            with _section(context, level, current_style):
                story.extend(convert_blocks(k, v, context))
            continue
        if parsed is not None and parsed[0] not in RESERVED_CODES:
            _warn_unknown_block(k, parsed[0], context)
        if slides_at_this_level:
            # Counted on the context, so slides from an `_include` at the top level
            # continue the deck rather than starting it again.
            slide_count = context.get(SLIDE_COUNT_KEY, 0)
            story.extend(build_slide(k, v, context, current_style, first=slide_count == 0))
            context[SLIDE_COUNT_KEY] = slide_count + 1
            continue
        content_level = level
        if check_for_paragraph(k, context):
            # If this section's content opens with a `_textstyle` switch, the
            # heading adopts that style too, so the whole section (title
            # included) is styled uniformly.
            heading_style = _leading_textstyle(v, context) or current_style
            heading = convert_paragraph(k, context, heading_style_name(level), heading_style)
            if heading:
                mark_outline(heading[0], level)
            story.extend(heading)
            content_level = level + 1
        story.extend(build_content(v, context, content_level, current_style))
    return story


@contextmanager
def _section(context: dict, level: int, text_style: str):
    """Sets context['section'] for the blocks built inside, restoring it after."""
    saved = context.get("section")
    context["section"] = {"level": level, "text_style": text_style}
    try:
        yield
    finally:
        if saved is None:
            context.pop("section", None)
        else:
            context["section"] = saved


def build_content(value, context: dict, level: int = 1, current_style: str = "default") -> list:
    """
    Returns the flowables for a section's content 'value' (the value under a heading,
    or a single list item). A heading inside 'value' gets 'level'.
    """
    if check_for_variable(value, context):
        return convert_variable(value, context)
    if check_for_paragraph(value, context):
        return convert_paragraph(value, context, "body", current_style)
    if check_for_tables(value, context):
        return convert_table(value, context)
    if isinstance(value, (list, dict)):
        # A bare list/mapping is a sequence of content items: strings become
        # paragraphs, mappings become subsections. Bullets/numbers require _ul/_ol.
        return build_story(value, context, level=level, current_style=current_style, top=False)
    return []


def list_items(kind: str, value, context: dict) -> list:
    """
    The items of a `_ul` / `_ol` ('kind' "ul" / "ol"): the YAML list itself, or
    the list a `$var` holds, computed at render time. Nothing (`_ul:`) is no items.
    """
    code = f"_{kind}"
    if value is None:
        return []
    if isinstance(value, (list, dict)):
        return value
    if not is_reference(value):
        raise YMPrintSyntaxException(
            f"{code} takes a list of items, or a $variable holding one, not {value!r}. "
            f"Write each item on its own line under {code}, starting with '- '."
        )
    name = get_variable_name(value)
    try:
        data = resolve(value, context["vars"])
    except KeyError:
        raise YMPrintSyntaxException(f"{code}: {value}, but no variable {name!r} is defined.") from None
    except VariableError as exc:
        raise YMPrintSyntaxException(f"{code}: {value}, but {exc}") from None
    try:
        return computed_list_items(data)
    except TypeError:
        raise YMPrintSyntaxException(
            f"{code}: {value} is a {type(data).__name__}, not a list. "
            f"{code} takes a list (nested lists for sub-items) or a mapping of items to their sub-lists."
            + (" To show text, use {{" + name + "}} instead." if isinstance(data, str) else "")
        ) from None


def convert_variable(value: str, context: dict) -> list:
    """
    Returns the flowables for a `$var` used as content. Tabular data (a list of
    mappings, or a DataFrame) renders as a table; anything else is an error.
    """
    name = get_variable_name(value)
    try:
        data = resolve(value, context["vars"])
    except KeyError:
        raise YMPrintSyntaxException(f"{value} is used as content but no variable {name!r} is defined.") from None
    except VariableError as exc:
        raise YMPrintSyntaxException(f"{value} is used as content, but {exc}") from None
    data = frame_rows(data)
    if is_table_data(data):
        return convert_table(data, context, templated=False)
    if looks_like_a_frame(data):
        raise YMPrintSyntaxException(
            f"{value} is a {type(data).__name__}, a DataFrame ymprint reads through pyarrow: "
            "install pyarrow (pip install pyarrow) where ymprint runs."
        )
    raise YMPrintSyntaxException(
        f"{value} is a {type(data).__name__}, but a $VAR used as content must be a table: "
        "a list of mappings (one per row) or a DataFrame. To show a value as text, use {{" + name + "}} instead."
    )


def _warn_unknown_block(key: str, code: str, context: dict) -> None:
    """
    A key that looks like a block (`_beamm`) but isn't one is rendered as a
    heading, as any other key is. That is usually a typo, so the author is told.
    """
    import difflib

    known = list(context["blocks"].codes())
    close = difflib.get_close_matches(code, known, n=1)
    hint = f" Did you mean {close[0]!r}?" if close else " Is its plugin installed?"
    warn_author(
        context,
        f"{key!r} looks like a block, but there is no {code!r} block, so it was rendered "
        f"as a heading.{hint}",
    )
