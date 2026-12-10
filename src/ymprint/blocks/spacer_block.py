from reportlab.platypus import Spacer

from .models import SpacerHeight


def convert_spacer(block_key: str, block_value: SpacerHeight, context: dict) -> list[Spacer]:
    """Vertical space. The value is its height in points."""
    return [Spacer(width=1, height=block_value or 0)]


convert_spacer.ym_schema = SpacerHeight
