from collections import ChainMap

from reportlab.platypus import Paragraph, Table, TableStyle

from . import blockstyles
from ..config.helpers import convert_color
from ..content_converters import format_cell, frame_rows, is_table_data, looks_like_a_frame, render_template, table_columns
from ..errors import BlockError
from ..variables import VariableError, is_reference, resolve
from .models import TableParams


def convert_table_block(block_key: str, block_value: TableParams, context: dict) -> list:
    """
    Renders tabular data (a list of mappings) as a table, with options for
    which columns to show, their headers and number formats, the row order, and
    per-row styles. Cells are values, not Jinja templates.
    """
    rows = table_rows(block_key, block_value.data, context)
    columns = block_value.columns or table_columns(rows)
    headers = block_value.headers
    formats = block_value.format
    for option, names in (("format", formats), ("headers", headers)):
        missing = [name for name in names if name not in columns]
        if missing:
            raise BlockError(block_key, f"Block {block_key!r}: {option} names unknown column(s) {missing}.")
    rows = sort_rows(block_key, rows, block_value.sort)

    table_data = [[str(headers.get(column, column)) for column in columns]]
    for row in rows:
        table_data.append([format_cell(row.get(column), formats.get(column)) for column in columns])
    table = Table(table_data, style=context["tablestyles"]["rl"]["_tablestyle"], repeatRows=1)

    row_style = block_value.row_style
    if row_style:
        table.setStyle(TableStyle(row_style_commands(block_key, rows, row_style, context)))

    flowables = [table]
    caption = block_value.caption
    if caption:
        caption_style = blockstyles.get_text_styles(blockstyles.block_scale(context)).get("image_caption")
        caption = str(caption)
        flowables.append(Paragraph(caption, style=caption_style))
    return flowables


convert_table_block.ym_schema = TableParams


def table_rows(block_key: str, data, context: dict) -> list:
    """Returns the rows of 'data': a list of mappings or a DataFrame, or the name of a variable holding one."""
    if isinstance(data, str):
        reference = data if data.startswith("$") else f"${data}"
        if not is_reference(reference):
            raise BlockError(block_key, f"Block {block_key!r}: 'data' {data!r} is not a variable name.")
        try:
            data = resolve(reference, context["vars"])
        except KeyError as exc:
            raise BlockError(block_key, f"Block {block_key!r}: no variable or data source named {exc.args[0]!r}.") from None
        except VariableError as exc:
            raise BlockError(block_key, f"Block {block_key!r}: {exc}") from None
    data = frame_rows(data)
    if looks_like_a_frame(data):
        raise BlockError(
            block_key,
            f"Block {block_key!r}: 'data' is a {type(data).__name__}, a DataFrame ymprint reads through pyarrow: "
            "install pyarrow (pip install pyarrow) where ymprint runs.",
        )
    if not is_table_data(data):
        raise BlockError(
            block_key,
            f"Block {block_key!r}: 'data' must be a list of mappings (one per row) or a DataFrame, "
            f"not {type(data).__name__}.",
        )
    return data


def sort_rows(block_key: str, rows: list, keys: list) -> list:
    """
    Returns 'rows' sorted by the columns in 'keys', in priority order. A key
    starting with '-' sorts that column in descending order.
    """
    if isinstance(keys, str):
        keys = [keys]
    rows = list(rows)
    # Python's sort is stable, so sorting by the lowest-priority key first leaves
    # the rows ordered by every key.
    for key in reversed(keys):
        descending = key.startswith("-")
        column = key.lstrip("-")
        try:
            rows.sort(key=lambda row: row[column], reverse=descending)
        except KeyError:
            raise BlockError(block_key, f"Block {block_key!r}: cannot sort by {column!r}; not every row has it.") from None
    return rows


def row_style_commands(block_key: str, rows: list, row_style: str, context: dict) -> list:
    """
    Returns the TableStyle commands that colour each row by its style: the name
    'row_style' (a Jinja template, with `row` the row's mapping) renders to.
    """
    styles = context["tablestyles"]["ymprint"].body.rows.styles
    commands = []
    for index, row in enumerate(rows, start=1):
        name = render_template(row_style, ChainMap({"row": row}, context["vars"])).strip()
        if not name:
            continue
        if name not in styles:
            raise BlockError(
                block_key,
                f"Block {block_key!r}: row style {name!r} is not defined. "
                f"Defined row styles (_tablestyle.body.rows.styles): {sorted(styles)}.",
            )
        commands.append(("BACKGROUND", (0, index), (-1, index), convert_color(styles[name])))
    return commands
