from reportlab.platypus import Table, KeepTogether
from . import content_box
from .code_block_styles import CodeLookError, python_code_block
from ..errors import BlockError, PythonBlockError, YmprintAuthoringError, block_filename
from typing import Callable



def convert_python_block(block_key: str, block_value: dict, context: dict) -> list[KeepTogether]:
    # Need an admonition block style or style modification
    source = block_value['source']
    caption = block_value.get('caption')
    line_numbers = block_value.get('line_numbers')
    width_ratio = block_value.get('width_ratio', 0.75)
    available_width = content_box(context)['width']
    text_spacing = context['styles']['ymprint'].body.spacing
    text_size = context['styles']['ymprint'].body.size
    space_around = text_spacing * text_size
    namespace = block_value.get('namespace')
    if namespace is not None:
        context['vars'][namespace] = {}
    local_namespace = context['vars'][namespace] if namespace is not None else context['vars']
    try:
        # A filename of its own (not "<string>"), so a traceback through a function
        # this block defines shows this block's lines, not the failing block's.
        code = compile(source, block_filename(block_key, source), "exec")
        exec(code, globals=context['vars'], locals=local_namespace)
    except YmprintAuthoringError:
        # ymprint's own message (a data source that can't be read, say) says
        # what is wrong; ymprint's frames under the author's line don't help.
        raise
    except Exception as e:
        # The author's own code raised — surface it as an authoring error that
        # keeps the source and traceback for a compact, actionable report.
        raise PythonBlockError(block_key, source, e) from e
    if block_value.get("echo", True):
        try:
            code_block = python_code_block(
                source, available_width * width_ratio, context, caption=caption,
                show_line_numbers=line_numbers,
                theme=block_value.get('theme'), size=block_value.get('size'),
            )
        except CodeLookError as exc:
            raise BlockError(block_key, str(exc)) from exc
        code_block.spaceBefore = space_around
        code_block.spaceAfter = space_around
        return [KeepTogether(code_block)]
    return []
