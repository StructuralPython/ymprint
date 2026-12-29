"""
The `_conditional` structural key: content shown only when a condition holds.

    _conditional:
      condition: span > 6 m and kind in ["beam", "girder"]
      content:
        - The span needs a deflection check.
      else: No deflection check is needed.

`condition` is a small expression over the document's variables, written with
bare names as in a `_py` block. It may use:

- and, or, not, in, not in, is, is not, and comparisons (== != < <= > >=);
- arithmetic (+ - * / // % **) and unary + and -;
- attributes and indexing (beam.span, loads["floor"], members[0]);
- literals: numbers, strings, True/False/None, lists, tuples and sets;
- unit literals, a number then a space then units (10 ft, 2.4 kPa, 5 kN/m),
  read with forallpeople in its active environment.

Nothing else is evaluated: no function or method calls, no names or
attributes that start with an underscore. The expression is never passed to
eval(); it is parsed with ast and walked here.

`content` and `else` hold what a section can hold (text, blocks, headings,
lists), built at the heading level the `_conditional` sits at. Only the branch
that is chosen is built, so a `_py` block in the other branch does not run.
"""

from __future__ import annotations

import ast
import operator
import re
from typing import Any, Optional

from .blocks import SEEN_KEY
from .blocks.registry import parse_block_key
from .errors import BlockError

CONDITIONAL_CODE = "_conditional"
KEYS = ("condition", "content", "else")
REQUIRED = ("condition", "content")

# A unit literal: a number not glued to a name (x1, 1.5e3 ok), whitespace, then
# unit text with no spaces in it (ft, kN/m, mm**4, kip·ft). Python keywords
# after a number (10 in xs, 3 if ...) are operators, not units.
_UNIT_LITERAL = re.compile(
    r"(?<![\w.])(?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)"
    r"[ \t]+(?P<unit>[^\W\d_][^\s()\[\]{},:'\"=<>!+-]*)"
)
_KEYWORDS = {"and", "or", "not", "in", "is", "if", "else", "for", "lambda", "True", "False", "None"}
# String literals, so unit literals inside quotes are left alone.
_STRING = re.compile(r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*\"""")
_QUANTITY_NAME = "__ym_quantity_{}"

_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}
_COMPARE_OPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}
# Past this, `**` with whole numbers could take the render down (10 ** 10 ** 10).
_MAX_EXPONENT = 1000

_NOT_ALLOWED = {
    ast.Call: "function calls",
    ast.Lambda: "lambdas",
    ast.IfExp: "`x if c else y`",
    ast.NamedExpr: "`:=`",
    ast.ListComp: "comprehensions", ast.SetComp: "comprehensions",
    ast.DictComp: "comprehensions", ast.GeneratorExp: "comprehensions",
    ast.Dict: "dict literals",
    ast.JoinedStr: "f-strings",
    ast.Starred: "`*` unpacking",
    ast.Await: "await", ast.Yield: "yield", ast.YieldFrom: "yield",
    ast.BitAnd: "`&` (use `and`)", ast.BitOr: "`|` (use `or`)", ast.BitXor: "`^`",
    ast.LShift: "`<<`", ast.RShift: "`>>`", ast.Invert: "`~`", ast.MatMult: "`@`",
}


def extract_conditional(k, v) -> Optional[tuple[str, Any]]:
    """
    Returns (key, value) when this element is a `_conditional`, else None. Handles
    the mapping-key form (`_conditional: ...`) and the single-key list-item form
    (`- _conditional: ...`). `_conditional_<id>` keeps keys unique in a mapping.
    """
    if _is_conditional_key(k):
        return k, v
    if k is None and isinstance(v, dict) and len(v) == 1:
        (only_key, only_value), = v.items()
        if _is_conditional_key(only_key):
            return only_key, only_value
    return None


def _is_conditional_key(key) -> bool:
    parsed = parse_block_key(key)
    return parsed is not None and parsed[0] == CONDITIONAL_CODE


def conditional_options(key: str, value: Any) -> dict:
    """Returns the `_conditional` mapping 'value', checked: its keys, and the required ones."""
    if not isinstance(value, dict):
        raise BlockError(key, f"{key} takes a mapping with `condition`, `content` and, optionally, `else`; "
                              f"got {type(value).__name__}.")
    unknown = [str(k) for k in value if k not in KEYS]
    if unknown:
        raise BlockError(key, f"{key}: unknown key {', '.join(repr(u) for u in unknown)}; "
                              "the keys are condition, content and else.")
    missing = [k for k in REQUIRED if k not in value]
    if missing:
        raise BlockError(key, f"{key} needs {' and '.join(f'`{m}`' for m in missing)}.")
    return value


def build_conditional(key: str, value: Any, context: dict, level: int, current_style: str, top: bool) -> list:
    """Returns the flowables of the branch of `_conditional` 'value' that its condition picks."""
    seen = context.setdefault(SEEN_KEY, {})
    stack = tuple(context.get("include_stack") or ())
    seen[(stack, key)] = occurrence = seen.get((stack, key), 0) + 1
    try:
        options = conditional_options(key, value)
        holds = evaluate_condition(key, options["condition"], context["vars"])
    except BlockError as exc:
        exc.block_occurrence = occurrence  # so an editor finds this `_conditional`
        raise
    chosen, skipped = ("content", "else") if holds else ("else", "content")
    # The skipped branch's blocks still count, as if built: "the Nth block with key K"
    # then means the same block whichever branch a render takes.
    if not holds:
        count_blocks(options.get(skipped), context, stack)
    story = _build_branch(options.get(chosen), context, level, current_style, top)
    if holds:
        count_blocks(options.get(skipped), context, stack)
    return story


def _build_branch(chosen: Any, context: dict, level: int, current_style: str, top: bool) -> list:
    from .story_builder import build_content, build_story

    if chosen is None:
        return []
    if isinstance(chosen, (list, dict)):
        # As an `_include` is: headings inside become slides in slide mode at the top.
        return build_story(chosen, context, level=level, current_style=current_style, top=top)
    return build_content(chosen, context, level, current_style)


def count_blocks(value: Any, context: dict, stack: tuple) -> None:
    """
    Adds the blocks in 'value' (a branch that isn't built) to the document's block
    counts, as the story builder would meet them: registered blocks and
    `_conditional`s (both branches), not the items of `_ul`/`_ol` nor a partial's blocks.
    """
    seen = context.setdefault(SEEN_KEY, {})
    registered = context["blocks"]

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for k, v in node.items():
                parsed = parse_block_key(k)
                if parsed is None:
                    walk(v)  # a heading: its content
                elif parsed[0] == CONDITIONAL_CODE:
                    seen[(stack, k)] = seen.get((stack, k), 0) + 1
                    if isinstance(v, dict):
                        walk(v.get("content"))
                        walk(v.get("else"))
                elif parsed[0] in registered:
                    seen[(stack, k)] = seen.get((stack, k), 0) + 1

    walk(value)


# --- the condition ----------------------------------------------------------------------

def evaluate_condition(key: str, condition: Any, variables) -> bool:
    """
    Returns whether 'condition' (an expression str, or a YAML true/false) holds,
    looking names up in 'variables'. Raises BlockError, naming 'key', for an
    expression that isn't allowed, a name that isn't defined, or one that fails.
    """
    if isinstance(condition, bool):
        return condition
    if not isinstance(condition, str) or not condition.strip():
        raise BlockError(key, f"{key}: `condition` must be an expression, e.g. span > 6 m, or true/false; "
                              f"got {condition!r}.")
    tree, quantities = parse_condition(key, condition)
    names = _Names(key, variables, quantities)
    try:
        return bool(_evaluate(tree.body, names, key, condition))
    except BlockError:
        raise
    except Exception as exc:
        raise BlockError(key, f"{key}: the condition {condition!r} failed: {type(exc).__name__}: {exc}") from None


def parse_condition(key: str, condition: str) -> tuple[ast.Expression, dict[str, Any]]:
    """
    Returns the checked syntax tree of 'condition', with its unit literals
    replaced by names, and {name: quantity} for them.
    """
    if "$" in condition:
        raise BlockError(key, f"{key}: write variables in the condition without `$`, e.g. span > 6 m "
                              f"(got {condition!r}).")
    source, units = _replace_unit_literals(condition)
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError as exc:
        raise BlockError(key, f"{key}: the condition {condition!r} is not a valid expression ({exc.msg}).") from None
    for node in ast.walk(tree):
        _check_node(key, node, condition, source)
    quantities = {name: _quantity(key, text) for name, text in units.items()}
    return tree, quantities


def condition_names(condition: Any) -> list[str]:
    """The variable names 'condition' reads (for tools that scan documents); [] if it doesn't parse."""
    if not isinstance(condition, str):
        return []
    try:
        tree = ast.parse(_replace_unit_literals(condition)[0].strip(), mode="eval")
    except SyntaxError:
        return []
    found = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Name) and not n.id.startswith("__ym_")),
                   key=lambda n: n.col_offset)
    found = [n.id for n in found]
    return list(dict.fromkeys(found))


def _replace_unit_literals(condition: str) -> tuple[str, dict[str, str]]:
    units: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        if match.group("unit") in _KEYWORDS:
            return match.group(0)
        name = _QUANTITY_NAME.format(len(units))
        units[name] = f"{match.group('number')} {match.group('unit')}"
        return name

    out, last = [], 0
    for string in _STRING.finditer(condition):
        out.append(_UNIT_LITERAL.sub(replace, condition[last:string.start()]))
        out.append(string.group(0))
        last = string.end()
    out.append(_UNIT_LITERAL.sub(replace, condition[last:]))
    return "".join(out), units


def _quantity(key: str, text: str) -> Any:
    try:
        import forallpeople
    except ImportError:
        raise BlockError(key, f"{key}: the unit literal {text!r} needs forallpeople: "
                              "pip install forallpeople (or write the number without units).") from None
    try:
        return forallpeople.parse(text)
    except ValueError as exc:
        raise BlockError(key, f"{key}: the unit literal {text!r} could not be read: {exc}") from None


def _check_node(key: str, node: ast.AST, condition: str, source: str) -> None:
    what = _NOT_ALLOWED.get(type(node))
    if what is not None:
        segment = ast.get_source_segment(source, node) if hasattr(node, "lineno") else None
        shown = f": {segment}" if segment else ""
        raise BlockError(key, f"{key}: {what} aren't allowed in a condition{shown} "
                              f"(in {condition!r}). Compute the value in a _py block first.")
    if isinstance(node, ast.Name) and node.id.startswith("__") and not node.id.startswith("__ym_quantity_"):
        raise BlockError(key, f"{key}: names that start with `__` aren't allowed in a condition: {node.id}.")
    if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
        raise BlockError(key, f"{key}: attributes that start with `_` aren't allowed in a condition: .{node.attr}.")


class _Names:
    def __init__(self, key: str, variables, quantities: dict[str, Any]):
        self.key, self.variables, self.quantities = key, variables, quantities

    def __getitem__(self, name: str) -> Any:
        if name in self.quantities:
            return self.quantities[name]
        try:
            return self.variables[name]
        except KeyError:
            raise BlockError(self.key, f"{self.key}: no variable {name!r} is defined. Define it in `_vars`, "
                                       "a _py block above, or a `_data` source.") from None


def _evaluate(node: ast.AST, names: _Names, key: str, condition: str) -> Any:
    def ev(n: ast.AST) -> Any:
        return _evaluate(n, names, key, condition)

    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return names[node.id]
    if isinstance(node, ast.BoolOp):
        result = None
        for operand in node.values:
            result = ev(operand)
            if isinstance(node.op, ast.And) and not result:
                return result
            if isinstance(node.op, ast.Or) and result:
                return result
        return result
    if isinstance(node, ast.UnaryOp):
        return _UNARY_OPS[type(node.op)](ev(node.operand))
    if isinstance(node, ast.BinOp):
        left, right = ev(node.left), ev(node.right)
        if isinstance(node.op, ast.Pow) and isinstance(right, (int, float)) and abs(right) > _MAX_EXPONENT:
            raise BlockError(key, f"{key}: the exponent {right} in {condition!r} is too large.")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Compare):
        left = ev(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            right = ev(comparator)
            if not _COMPARE_OPS[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Attribute):
        value = ev(node.value)
        try:
            return getattr(value, node.attr)
        except AttributeError:
            if isinstance(value, dict) and node.attr in value:
                return value[node.attr]  # loads.floor, as in {{ loads.floor }}
            raise BlockError(key, f"{key}: {ast.unparse(node.value)} has no attribute {node.attr!r} "
                                  f"(in {condition!r}).") from None
    if isinstance(node, ast.Subscript):
        return ev(node.value)[ev(node.slice)]
    if isinstance(node, ast.Slice):
        return slice(*(ev(part) if part is not None else None for part in (node.lower, node.upper, node.step)))
    if isinstance(node, ast.List):
        return [ev(e) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(ev(e) for e in node.elts)
    if isinstance(node, ast.Set):
        return {ev(e) for e in node.elts}
    segment = ast.get_source_segment(condition, node) or type(node).__name__
    raise BlockError(key, f"{key}: {segment!r} isn't allowed in a condition (in {condition!r}).")
