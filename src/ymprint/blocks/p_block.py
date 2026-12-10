from reportlab.platypus import Paragraph, Spacer
from ..content_converters import convert_paragraph
from ..exceptions import YMPrintSyntaxException
from .models import ParagraphParams


def _resolve_family(style_name: str, context: dict) -> str:
    """
    Returns 'style_name' if it names a known text style family, else raises.

    Kept local (rather than importing story_builder._resolve_style) to avoid a
    circular import: story_builder imports the block registry from this package.
    """
    families = context["styles"].get("families", {})
    if style_name in families:
        return style_name
    raise YMPrintSyntaxException(
        f"Text style {style_name!r} not found. Available styles: {list(families.keys())}"
    )


def convert_p_block(block_key: str, block_value: ParagraphParams, context: dict) -> list[Paragraph | Spacer]:
    """
    Renders a standalone paragraph, so an author can emit body text after another
    block without first introducing a heading key. The value is the text, or a
    mapping with `content` (or `text`) and a text `style`.
    """
    family = _resolve_family(block_value.style, context)
    return convert_paragraph(block_value.content, context, "body", family)


convert_p_block.ym_schema = ParagraphParams
