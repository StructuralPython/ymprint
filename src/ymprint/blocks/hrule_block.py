from reportlab.platypus import HRFlowable

from ..config.helpers import parse_width
from .models import RuleParams


def convert_hrule(block_key: str, block_value: RuleParams, context: dict) -> list[HRFlowable]:
    """A horizontal rule. Leave the value empty for the defaults."""
    font_size = context['styles']['ymprint'].body.size
    spacing = context['styles']['ymprint'].body.spacing
    space_around = font_size * spacing
    return [HRFlowable(
        width=parse_width(block_value.width_ratio),
        color=block_value.color,
        lineCap=block_value.cap,
        thickness=block_value.thickness,
        spaceBefore=space_around,
        spaceAfter=space_around,
    )]


convert_hrule.ym_schema = RuleParams
