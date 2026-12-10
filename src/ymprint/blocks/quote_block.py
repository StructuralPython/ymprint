from reportlab.platypus import Paragraph, Table

from . import blockstyles, content_box
from .models import QuoteParams


def convert_quote_block(block_key: str, block_value: QuoteParams, context: dict) -> list[Table]:
    """A quotation with an attribution line."""
    available_width = content_box(context)['width']
    block_width = 0.8 * available_width
    scale = blockstyles.block_scale(context)
    styles = blockstyles.get_text_styles(scale)
    rows = [[Paragraph(block_value.quote, styles["blockquote_body"])]]
    if block_value.attribution is not None:
        attr_text = f"\u2014 {block_value.attribution}"   # em-dash prefix
        rows.append([Paragraph(attr_text, styles["blockquote_attribution"])])
    tbl = Table(rows, colWidths=[block_width], style=blockstyles.get_table_style("blockquote", scale))
    return [tbl]


convert_quote_block.ym_schema = QuoteParams
