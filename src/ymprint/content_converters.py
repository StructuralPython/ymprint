from collections import ChainMap
from collections.abc import Mapping
from itertools import cycle
from typing import Optional, TypeAlias, Union
from reportlab.platypus import (
    Paragraph,
    Spacer,
    Table,
    Image,
    HRFlowable,
    ListFlowable,
    KeepTogether,
)
from xml.sax.saxutils import escape

from reportlab.lib.fonts import tt2ps
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from jinja2 import Template, Environment, DebugUndefined
from jinja2.exceptions import UndefinedError
from ymprint.errors import TextTemplateError
from ymprint.config.docstyles import ReportStyles
from ymprint.config.font_registry import FALLBACK_FONT, font_has_glyph
from .markdown.inline import convert_inline_markdown


RLFlowables: TypeAlias = Union[Paragraph, Spacer, Table, KeepTogether, Image]
jinja_env = Environment(undefined=DebugUndefined)


def render_template(text: str, variables: dict) -> str:
    """
    Returns 'text' rendered as a Jinja template with 'variables'.

    The variables are used as the template's context directly rather than
    copied (as Template.render does), so a lazily loaded `_data` source is only
    read when the template actually uses it.
    """
    template = jinja_env.from_string(text)
    context = template.new_context(ChainMap(variables, template.globals), shared=True)
    try:
        return jinja_env.concat(template.root_render_func(context))
    except UndefinedError as exc:
        raise TextTemplateError(text, exc) from None
    except Exception:
        return jinja_env.handle_exception()

def _family_sheet(context: dict, current_style: str):
    """Returns the reportlab StyleSheet1 for the active text style family."""
    families = context["styles"].get("families")
    if families is not None and current_style in families:
        return families[current_style]["rl"]
    # Back-compat: fall back to the single default stylesheet.
    return context["styles"]["rl"]["_style"]


def _family_model(context: dict, current_style: str):
    """Returns the ymprint StyleFamily model for the active text style family."""
    families = context["styles"].get("families")
    if families is not None and current_style in families:
        return families[current_style]["ymprint"]
    return context["styles"]["ymprint"]


def _wants_underline(context: dict, text_style: str, current_style: str) -> bool:
    """Whether the active family's style for this role requests an underline."""
    family = _family_model(context, current_style)
    if text_style.startswith("h"):
        return bool(getattr(family.headings, "underline", False))
    return bool(getattr(family.body, "underline", False))


def convert_paragraph(value: str, context: dict, text_style: str = "body", current_style: str = "default") -> list[Paragraph]:
    """Returns a Paragraph obj"""
    style = _family_sheet(context, current_style)[text_style]
    underline = _wants_underline(context, text_style, current_style)
    paragraphs = value.split("\n")
    paras = []
    for para in paragraphs:
        para_md = convert_inline_markdown(para)
        rendered = render_template(para_md, context['vars'])
        if underline:
            rendered = f"<u>{rendered}</u>"
        rl_para = Paragraph(rendered, style=style)
        paras.append(rl_para)

        paras.append(Spacer(1, 5))
    return paras

class ShownText(str):
    """
    A list item computed at render time (from a `$var`): text to show as it is,
    not a template or Markdown, as a data table's cells are.
    """


def computed_list_items(data) -> list:
    """
    The items of a list computed at render time (a `$var`'s value), in the form
    convert_ul / convert_ol read: each item a ShownText, a nested list a list.

    As in the YAML, a nested list (or tuple, or any other sequence) is a sub-list
    of the item before it, and a mapping is items with their sub-lists:
    {'Gravity': ['Dead', 'Live']} is 'Gravity' with 'Dead' and 'Live' under it.
    Raises TypeError for a value that isn't a list.
    """
    if isinstance(data, Mapping):
        data = [data]
    elif not _is_sequence(data):
        raise TypeError(type(data).__name__)
    items: list = []
    for elem in data:
        if isinstance(elem, Mapping):
            for key, sub in elem.items():
                items.append(ShownText(format_cell(key)))
                if isinstance(sub, Mapping) or _is_sequence(sub):
                    nested = computed_list_items(sub)
                    if nested:
                        items.append(nested)
                elif sub is not None:
                    items.append([ShownText(format_cell(sub))])
        elif _is_sequence(elem):
            nested = computed_list_items(elem)
            if nested:
                items.append(nested)
        else:
            items.append(ShownText(format_cell(elem)))
    return items


def _is_sequence(value) -> bool:
    """Whether 'value' is a list of items: any iterable but text and mappings."""
    if isinstance(value, (str, bytes, Mapping)) or looks_like_a_frame(value):
        return False
    try:
        iter(value)
    except TypeError:
        return False
    return True


def _list_item_text(elem, context: dict) -> str:
    """
    Returns the rendered paragraph text for one list item. An empty item (a bare
    `-` in the YAML, which loads as None) renders as a blank bullet.
    """
    if isinstance(elem, ShownText):
        return escape(elem) or "&nbsp;"
    if elem is None:
        return "&nbsp;"
    para_md = convert_inline_markdown(str(elem))
    return render_template(para_md, context['vars'])


def _expand_list_items(items) -> list:
    """
    Flattens the mapping form of a nested list item into the item and its sub-list:

        - one:          ->  ['one', ['a', 'b']]
          - a
          - b

    A mapping with several keys yields each key followed by its sub-list. A key
    whose value is not a list (or is empty) is just an item.
    """
    expanded = []
    for elem in items:
        if isinstance(elem, Mapping):
            for key, sub in elem.items():
                expanded.append(key)
                if isinstance(sub, list) and sub:
                    expanded.append(sub)
                elif sub is not None:
                    expanded.append([sub])
        else:
            expanded.append(elem)
    return expanded


def _bullet_symbol_markup(symbol: str, font_name: str) -> str:
    """
    The bold bullet 'symbol' as markup. A symbol the bullet font can't draw (in
    either its regular or bold face) is drawn in the fallback font instead of
    as tofu.
    """
    escaped = escape(symbol)
    faces = [font_name]
    try:
        faces.append(tt2ps(font_name, 1, 0))
    except ValueError:
        pass
    if all(all(font_has_glyph(face, char) for char in symbol) for face in faces):
        return f"<b>{escaped}</b>"
    return f'<font name="{FALLBACK_FONT}"><b>{escaped}</b></font>'


def convert_ul(value: list[str], context: dict, level: int = 0, current_style: str = "default") -> list[ListFlowable]:
    ymp_style = _family_model(context, current_style)
    text_spacing = ymp_style.body.spacing
    text_size = ymp_style.body.size
    space_around = text_spacing * text_size / 2
    sheet = _family_sheet(context, current_style)
    # Size the bullet marker to the active body text size so it tracks the text
    # style (rather than the fixed `bullets.size` from config).
    bullet_style = ParagraphStyle('ul-item', parent=sheet['body'], bulletFontSize=text_size)
    bul_symbols = ymp_style.body.bullets.symbols
    level_index = level % len(bul_symbols)
    bul_symbol = bul_symbols[level_index]
    bullet_markup = _bullet_symbol_markup(bul_symbol, ymp_style.body.bullets.font)
    bul_color = ymp_style.body.bullets.rl_color
    bullet_color_hex = "#{:02x}{:02x}{:02x}".format(
        int(bul_color.red),
        int(bul_color.green),
        int(bul_color.blue),
    )
    bullet_contents = []
    for elem in _expand_list_items(value):
        if isinstance(elem, list):
            # A list item that is itself a list is a nested list: append the nested
            # ListFlowable (not the wrapping python list) so ReportLab indents it.
            sub_bullets = convert_ul(elem, context, level=level + 1, current_style=current_style)
            bullet_contents.extend(sub_bullets)
        else:
            rendered = _list_item_text(elem, context)
            bullet_content = Paragraph(f'<bullet color="{bullet_color_hex}">{bullet_markup}</bullet>{rendered}', bullet_style)
            bullet_contents.append(bullet_content)
            
    return [ListFlowable(bullet_contents, start=0, bulletType='bullet', spaceAfter=space_around)]

def convert_ol(value: list | dict, context: dict, level: int = 0, current_style: str = "default") -> list[ListFlowable]:
    sheet = _family_sheet(context, current_style)
    ymp_style = _family_model(context, current_style)
    # Number in the body font, at the body text size, so the numbers match the text.
    # (`bullets.font` is for bullet symbols.)
    bullet_style = ParagraphStyle(
        'ol-item',
        parent=sheet['body'],
        bulletFontName=ymp_style.body.font,
        bulletFontSize=ymp_style.body.size,
    )
    bul_color = ymp_style.body.bullets.rl_color
    bullet_color_hex = "#{:02x}{:02x}{:02x}".format(
        int(bul_color.red),
        int(bul_color.green),
        int(bul_color.blue),
    )
    # Accept a list (positional numbering) or a mapping (back-compat: numbered by
    # insertion order, keys ignored).
    items = list(value.values()) if isinstance(value, dict) else _expand_list_items(value)
    bullet_contents = []
    number = 1
    for elem in items:
        if isinstance(elem, (list, dict)):
            # A nested ordered list: append the nested ListFlowable itself so
            # ReportLab indents it (rather than a wrapping python list).
            sub_bullets = convert_ol(elem, context, level=level + 1, current_style=current_style)
            bullet_contents.extend(sub_bullets)
            continue
        rendered = _list_item_text(elem, context)
        bullet_content = Paragraph(f'<bullet color="{bullet_color_hex}">{number}. </bullet>{rendered}', bullet_style)
        bullet_contents.append(bullet_content)
        number += 1
    return [ListFlowable(bullet_contents, start=0, bulletType='bullet')]

def frame_rows(value):
    """
    A DataFrame as rows (a list of mappings, column names as text), so any can
    be a table; anything else is returned as it is. No DataFrame library is
    needed otherwise. Read, in order:

    - narwhals frames: their native frame;
    - lazy frames (polars LazyFrame, Dask): collected (computed) first;
    - polars: to_dicts();
    - pandas and frames like it (Modin...): to_dict("records"). An index that
      carries information (named, or not the default 0, 1, 2...) becomes the
      first column;
    - pyarrow Tables and RecordBatches: to_pylist();
    - cuDF and others with to_pandas() but none of the above: as pandas;
    - query results with columns and fetchall() (DuckDB relations);
    - anything with the Arrow PyCapsule stream (__arrow_c_stream__) or the
      DataFrame interchange protocol (__dataframe__): through pyarrow (or pandas,
      for the interchange protocol), if installed.
    """
    if value is None or isinstance(value, (str, bytes, list, tuple, Mapping)):
        return value
    module = type(value).__module__.split(".")[0]
    if module == "narwhals" and callable(getattr(value, "to_native", None)):
        return frame_rows(value.to_native())
    if module == "polars" and type(value).__name__ == "LazyFrame":
        return frame_rows(value.collect())
    if module.startswith("dask") and callable(getattr(value, "compute", None)):
        return frame_rows(value.compute())
    if hasattr(value, "columns") and callable(getattr(value, "to_dicts", None)):  # polars
        return [{str(k): v for k, v in row.items()} for row in value.to_dicts()]
    if hasattr(value, "columns") and callable(getattr(value, "to_dict", None)) and hasattr(value, "index"):  # pandas
        index = value.index
        plain = type(index).__name__ == "RangeIndex" and getattr(index, "name", None) is None \
            and getattr(index, "start", 0) == 0 and getattr(index, "step", 1) == 1
        if not plain:
            value = value.reset_index()
        return [{str(k): v for k, v in row.items()} for row in value.to_dict(orient="records")]
    if callable(getattr(value, "to_pylist", None)) and hasattr(value, "column_names"):  # pyarrow
        return [{str(k): v for k, v in row.items()} for row in value.to_pylist()]
    if callable(getattr(value, "to_pandas", None)) and hasattr(value, "columns"):  # cuDF and the like
        return frame_rows(value.to_pandas())
    columns = getattr(value, "columns", None)
    if callable(getattr(value, "fetchall", None)) and isinstance(columns, (list, tuple)):  # DuckDB relations
        names = [str(c) for c in columns]
        return [dict(zip(names, row)) for row in value.fetchall()]
    if hasattr(value, "__arrow_c_stream__"):
        try:
            import pyarrow
        except ImportError:
            return value
        return frame_rows(pyarrow.table(value))
    if hasattr(value, "__dataframe__"):
        try:
            from pyarrow.interchange import from_dataframe
        except ImportError:
            try:
                from pandas.api.interchange import from_dataframe
            except ImportError:
                return value
        return frame_rows(from_dataframe(value))
    return value


def looks_like_a_frame(value) -> bool:
    """Whether 'value' offers a DataFrame protocol that frame_rows needs pyarrow or pandas to read."""
    return hasattr(value, "__arrow_c_stream__") or hasattr(value, "__dataframe__")


def is_table_data(value) -> bool:
    """Whether 'value' is tabular data: a non-empty list of mappings (the rows)."""
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(row, Mapping) for row in value)
    )


def table_columns(rows: list[Mapping]) -> list:
    """The column names of 'rows': every key, in order of first appearance."""
    return list(dict.fromkeys(key for row in rows for key in row))


def format_cell(value, spec: Optional[str] = None) -> str:
    """Returns a cell value as text, with the format string 'spec' (e.g. "{:.2f}") if given."""
    if value is None:
        return ""
    if spec is not None:
        return spec.format(value)
    return str(value)


def convert_table(value: list[dict], context: dict, templated: bool = True) -> list[Table]:
    """
    Returns a Table of the rows in 'value', one column per key.

    'templated': render each cell as a Jinja template. True for tables written
    in the YAML; False for data computed at render time (a `$var`), whose cells
    are values to show as they are, not templates.
    """
    table_style = context['tablestyles']['rl']['_tablestyle']
    column_headers = table_columns(value)
    table_data = [column_headers]
    for row in value:
        inner = []
        for column in column_headers:
            cell = row.get(column)
            if templated:
                inner.append(render_template(str(cell), context['vars']))
            else:
                inner.append(format_cell(cell))
        table_data.append(inner)
    return [Table(table_data, style=table_style)]
