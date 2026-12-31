
from typing import Union, TypeAlias

from reportlab.platypus import (
    Paragraph,
    Spacer,
    Table,
    Image,
    HRFlowable,
    KeepTogether,
)
from reportlab.lib.units import mm
from ymprint.config.docstyles import ReportStyles
from ..content_checks import check_for_variable
from ..variables import VariableError, name_of, resolve
from ..errors import BlockError, YmprintAuthoringError
from .registry import BlockExistsError, BlockRegistry, parse_block_key

RLFlowables: TypeAlias = Union[Paragraph, Spacer, Table, KeepTogether, Image]

YAML_Values: TypeAlias =Union[str, list, dict, float, int, None]


def content_box(context: dict) -> dict:
    """
    Returns the content box ({'anchor', 'width', 'height'}) that a block should size
    itself against: the slide frame it is being rendered into, if any, otherwise
    the conservative box shared by all page templates.
    """
    return context['frames'].get('current') or context['frames']['all_pages']


def section(context: dict) -> dict:
    """
    Returns where the block being rendered sits in the document:

        {"level": int, "text_style": str}

    'level' is the heading level a heading written at the block's position would
    get (1 for h1), so a block that renders its own headings starts them there.
    'text_style' is the name of the active text style family; its ReportLab
    styles are context["styles"]["families"][text_style]["rl"] (h1..h6, body).
    """
    return context.get("section") or {"level": 1, "text_style": "default"}


def warn_author(context: dict, message: str) -> None:
    """
    Records a warning for the author on the render's event (`ym convert` prints
    them), once per message. Rendering from Python also raises it as a
    UserWarning, pointing at the caller.
    """
    event = context.get("render_event")
    if event is not None:
        if message in event.warnings:
            return
        event.warnings.append(message)
    if event is None or event.mode == "api":
        import pathlib
        import warnings

        warnings.warn(message, skip_file_prefixes=(str(pathlib.Path(__file__).parents[1]),))


# Context key: how many times each block key has been rendered so far, per
# document (the main one, or a partial by its include stack).
SEEN_KEY = "block_occurrences"


def convert_blocks(block_key: str, block_value: YAML_Values, context: dict) -> list[RLFlowables]:
    """
    Renders one block. An authoring error from it is marked with where the
    block is: `block_key` and `block_occurrence`, the how-manyth block with that
    key it is in its document (1 for the first), so an editor can find it.
    """
    seen = context.setdefault(SEEN_KEY, {})
    where = (tuple(context.get("include_stack") or ()), block_key)
    seen[where] = occurrence = seen.get(where, 0) + 1
    try:
        return _convert_block(block_key, block_value, context)
    except YmprintAuthoringError as exc:
        # The innermost block is marked first, as the error unwinds.
        if getattr(exc, "block_occurrence", None) is None:
            exc.block_occurrence = occurrence
            if getattr(exc, "block_key", None) is None:
                exc.block_key = block_key
        raise


def _convert_block(block_key: str, block_value: YAML_Values, context: dict) -> list[RLFlowables]:
    parsed = parse_block_key(block_key)
    if parsed is None:
        raise ValueError(f"Block code not found within block key: {block_key=}")
    block_code, _block_id = parsed
    blocks: BlockRegistry = context["blocks"]
    block_converter = blocks.get(block_code)
    if block_converter is None:
        raise BlockError(
            block_key,
            f"Unknown block {block_code!r} (from key {block_key!r}). "
            f"Available blocks: {sorted(blocks.codes())}. A block from another package "
            "is available once that package is installed.",
        )
    # A block can ask for its value as written (`convert.raw_value = True`), e.g. to
    # see the names of the `$var`s in it.
    if getattr(block_converter, "raw_value", False):
        block_value_w_python_objects = block_value
    else:
        try:
            block_value_w_python_objects = retrieve_block_variables(block_value, context)
        except VariableError as exc:
            raise BlockError(block_key, f"Block {block_key!r}: {exc}") from exc
    # A block with choices (`convert.ym_choices`): each field's value must be one of
    # the choices its other fields leave, checked as written, before the schema.
    from ..choices import ChoicesContext, check_choices, choices_function, schema_fields

    choices = choices_function(block_converter)
    if choices is not None:
        check_choices(block_key, choices, block_value_w_python_objects,
                      ChoicesContext(context.get("base_dir"), context.get("project_root")),
                      schema_fields(block_converter))
    # A block that declares its value's shape (`convert.ym_schema`) gets the value
    # validated, as a model instance when the schema is a model.
    schema = getattr(block_converter, "ym_schema", None)
    if schema is not None:
        from ..schema import validate_block_value

        block_value_w_python_objects = validate_block_value(block_key, schema, block_value_w_python_objects)
        # Its text fields may hold {{ }} templates, rendered as a paragraph's are.
        block_value_w_python_objects = _render_templates(block_key, schema, block_value_w_python_objects, context)
    try:
        flowables = block_converter(block_key, block_value_w_python_objects, context)
    except YmprintAuthoringError:
        # Already a friendly, author-facing error (e.g. PythonBlockError) — let it
        # propagate so the CLI can render it as-is.
        raise
    except Exception as exc:
        # An author mistake (missing key, empty/None value, wrong shape) surfaced as
        # a raw KeyError/TypeError/AttributeError. Wrap it so live mode reports it
        # instead of crashing.
        raise BlockError(block_key, _explain_block_error(block_key, exc)) from exc
    return flowables


def _render_templates(block_key: str, schema, value, context: dict):
    from jinja2 import TemplateSyntaxError

    from ..content_converters import render_template
    from .templating import render_text_fields

    try:
        return render_text_fields(value, schema, lambda text: render_template(text, context["vars"]))
    except TemplateSyntaxError as exc:
        raise BlockError(block_key, f"Block {block_key!r}: a {{{{ }}}} template has a syntax error: {exc.message}.") from None


def _explain_block_error(block_key: str, exc: Exception) -> str:
    """Turn a raw exception from a block converter into an author-facing message."""
    if isinstance(exc, KeyError):
        missing = exc.args[0] if exc.args else exc
        return (
            f"Block {block_key!r} is missing a required field: {missing!r}."
        )
    if isinstance(exc, TypeError) and "NoneType" in str(exc):
        return (
            f"Block {block_key!r} was left empty (or has no value). "
            f"Provide the fields this block needs."
        )
    if isinstance(exc, AttributeError) and "'NoneType'" in str(exc):
        return (
            f"Block {block_key!r} was left empty (or has no value). "
            f"Provide the fields this block needs."
        )
    return f"Block {block_key!r} could not be rendered: {type(exc).__name__}: {exc}"


def retrieve_block_variables(block_value: YAML_Values, context: dict) -> YAML_Values:
    """
    Returns 'block_value' but with list values or dictionary values that have
    the "$VAR" syntax substituted with the object values. A path (`$beam.span`,
    `$loads[0]`) is followed as in a Jinja template; one that leads nowhere raises
    VariableError. A `$name` whose variable isn't defined is left as it is.
    """
    if isinstance(block_value, str) and check_for_variable(block_value, context):
        try:
            return resolve(block_value, context['vars'])
        except KeyError:
            return block_value
    elif isinstance(block_value, list):
        acc = []
        for elem in block_value:
            new_elem = retrieve_block_variables(elem, context)
            acc.append(new_elem)
        return acc
    elif isinstance(block_value, dict):
        acc = {}
        for k, v in block_value.items():
            new_v = retrieve_block_variables(v, context)
            acc.update({k: new_v})
        return acc
    else:
        return block_value


def get_variable_name(var_string: str) -> str:
    """The variable a `$var` reference starts from: `beam` for `$beam.span`."""
    return name_of(var_string)
