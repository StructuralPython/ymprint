from reportlab.platypus import Table, Paragraph, Spacer, KeepTogether
from . import content_box
from typing import Callable
from . import blockstyles
from .models import AdmonitionText

def generate_admonition_block(kind: str) -> Callable:
    """
    Returns a callable to render that particular admonition type
    """
    

    def convert_admonition_block(block_key: str, block_value: str, context: dict) -> list[KeepTogether | Spacer]:
        # Need an admonition block style or style modification
        available_width = content_box(context)['width']
        text_spacing = context['styles']['ymprint'].body.spacing
        text_size = context['styles']['ymprint'].body.size
        space_around = text_spacing * text_size
        width_ratio = 0.8
        block_width = width_ratio * available_width
        value = block_value
        scale = blockstyles.block_scale(context)
        tablestyle = blockstyles.get_table_style(kind, scale)
        text_styles = blockstyles.get_text_styles(scale)
        body_textstyle = text_styles.get(f'admonition_{kind}_body')
        title_textstyle = text_styles.get(f'admonition_{kind}_title')
        notice = Paragraph(text=blockstyles.admonition_title_text(kind), style=title_textstyle)
        content = Paragraph(text=value, style=body_textstyle)
        table = Table(
            data=[[notice], [content]],
            colWidths=[block_width],
            style=tablestyle,
            spaceBefore=space_around,
            spaceAfter=space_around
        )    
        return [KeepTogether(table), Spacer(1, 10 * scale)]

    convert_admonition_block.__doc__ = f"A \"{kind}\" callout box. The value is its text."
    convert_admonition_block.ym_schema = AdmonitionText
    return convert_admonition_block
