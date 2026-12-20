import ast
import io
import tokenize

from reportlab.platypus import Table, KeepTogether
from . import content_box
from .code_block_styles import CodeLookError, python_code_block
from ..errors import BlockError, PythonBlockError, YmprintAuthoringError, block_filename
from .models import PythonParams
from .. import outputs



def convert_python_block(block_key: str, block_value: PythonParams, context: dict) -> list[KeepTogether]:
    """Runs Python in the document's variables; what it creates is usable afterwards."""
    source = block_value.source
    caption = block_value.caption
    line_numbers = block_value.line_numbers
    width_ratio = block_value.width_ratio
    available_width = content_box(context)['width']
    text_spacing = context['styles']['ymprint'].body.spacing
    text_size = context['styles']['ymprint'].body.size
    space_around = text_spacing * text_size
    namespace = block_value.namespace
    if namespace is not None:
        context['vars'][namespace] = {}
    local_namespace = context['vars'][namespace] if namespace is not None else context['vars']
    with outputs.block_run(block_key) as run:
        try:
            # A filename of its own (not "<string>"), so a traceback through a function
            # this block defines shows this block's lines, not the failing block's.
            body, last = split_last_expression(source, block_filename(block_key, source))
            exec(body, globals=context['vars'], locals=local_namespace)
            if last is not None:
                # A bare expression on the last line: evaluated as before, and its
                # value is shown in an editor's output area (unless it ends with ';').
                value = eval(last, context['vars'], local_namespace)
                if run is not None and value is not None and not ends_with_semicolon(source):
                    run.display(value)
        except YmprintAuthoringError as e:
            # ymprint's own message (a data source that can't be read, say) says
            # what is wrong; ymprint's frames under the author's line don't help.
            if run is not None:
                run.error(e)
            raise
        except Exception as e:
            # The author's own code raised — surface it as an authoring error that
            # keeps the source and traceback for a compact, actionable report.
            error = PythonBlockError(block_key, source, e)
            if run is not None:
                run.error(error)
            raise error from e
    if block_value.echo:
        try:
            code_block = python_code_block(
                source, available_width * width_ratio, context, caption=caption,
                show_line_numbers=line_numbers,
                theme=block_value.theme, size=block_value.size,
            )
        except CodeLookError as exc:
            raise BlockError(block_key, str(exc)) from exc
        code_block.spaceBefore = space_around
        code_block.spaceAfter = space_around
        return [KeepTogether(code_block)]
    return []


convert_python_block.ym_schema = PythonParams


def split_last_expression(source: str, filename: str):
    """
    The block's code compiled in two parts: everything but a final bare
    expression ("exec"), and that expression ("eval"), or None when the last
    statement isn't one. Line numbers are the source's own. Running the two in
    turn does exactly what running the whole source does.
    """
    tree = ast.parse(source, filename, "exec")
    last = None
    if tree.body and isinstance(tree.body[-1], ast.Expr):
        last = compile(ast.Expression(tree.body.pop().value), filename, "eval")
    return compile(tree, filename, "exec"), last


def ends_with_semicolon(source: str) -> bool:
    """Whether the code's last token is ';' (Jupyter's way to hide the last value)."""
    last = None
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type not in (tokenize.NEWLINE, tokenize.NL, tokenize.COMMENT, tokenize.ENDMARKER,
                                tokenize.INDENT, tokenize.DEDENT):
                last = tok
    except (tokenize.TokenError, SyntaxError):
        return False
    return last is not None and last.type == tokenize.OP and last.string == ";"
