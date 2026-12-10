"""
`$var` references: `$name`, and a path into it as in a Jinja template.

    $beam                 the variable
    $beam.span            an attribute, or else a key
    $beam['span']         a key, or else an attribute
    $loads[0]  $loads.0   an item by index
    $beam.supports[-1].kind

Each step is looked up exactly as `{{ beam.span }}` is in a template, with Jinja's
own `getattr` and `getitem`: a dot tries the attribute first and then the key, so
`$d.items` is the mapping's method (write `$d['items']` for a key named "items");
brackets try the key first.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Union

from jinja2 import Environment, Undefined

from .errors import YmprintAuthoringError

_env = Environment()

_NAME = r"[^\W\d]\w*"
_STEP = r"""\.\w+|\[\s*(?:-?\d+|'[^']*'|"[^"]*")\s*\]"""
# A string that is a reference: `$` (or several), a name, then steps.
PATTERN = rf"^\$+{_NAME}(?:{_STEP})*$"
_REFERENCE = re.compile(PATTERN)
_STEPS = re.compile(r"(?P<dot>\.(?P<attr>\w+))|\[\s*(?P<index>-?\d+|'(?P<sq>[^']*)'|\"(?P<dq>[^\"]*)\")\s*\]")

Key = Union[str, int]


class VariableError(YmprintAuthoringError):
    """A `$var` path that doesn't lead anywhere: its variable has no such key or attribute."""


@dataclass(frozen=True)
class Reference:
    text: str
    name: str
    # Each step: ("attr", name) for `.name`, ("item", key) for `[key]` and `.0`.
    steps: tuple[tuple[str, Key], ...]


def is_reference(value: Any) -> bool:
    """Whether 'value' is a `$var` reference, with or without a path."""
    return isinstance(value, str) and _REFERENCE.match(value) is not None


def parse(value: str) -> Reference:
    """The variable name and steps of reference 'value' (which is_reference)."""
    body = value.lstrip("$")
    name = re.match(_NAME, body).group(0)
    steps: list[tuple[str, Key]] = []
    for match in _STEPS.finditer(body, len(name)):
        if match.group("dot"):
            attr = match.group("attr")
            # As in Jinja, `.0` is an item: `$loads.0` is `$loads[0]`.
            steps.append(("item", int(attr)) if attr.isdigit() else ("attr", attr))
        elif match.group("sq") is not None or match.group("dq") is not None:
            steps.append(("item", match.group("sq") if match.group("sq") is not None else match.group("dq")))
        else:
            steps.append(("item", int(match.group("index"))))
    return Reference(value, name, tuple(steps))


def name_of(value: str) -> str:
    """The variable a reference starts from: `beam` for `$beam.span`."""
    return parse(value).name


def follow(obj: Any, ref: Reference) -> Any:
    """'obj' (the value of ref.name) followed through ref's steps, as Jinja would."""
    reached = f"${ref.name}"
    for kind, key in ref.steps:
        found = _env.getattr(obj, key) if kind == "attr" else _env.getitem(obj, key)
        if isinstance(found, Undefined):
            raise VariableError(_missing(obj, reached, kind, key))
        obj = found
        reached += f".{key}" if kind == "attr" else f"[{key!r}]"
    return obj


def resolve(value: str, variables: Mapping) -> Any:
    """
    The value 'value' refers to. Raises KeyError (with the name) when its variable
    isn't defined, and VariableError when the path leads nowhere.
    """
    ref = parse(value)
    if ref.name not in variables:
        raise KeyError(ref.name)
    return follow(variables[ref.name], ref)


def _missing(obj: Any, reached: str, kind: str, key: Key) -> str:
    if isinstance(obj, Mapping):
        keys = ", ".join(repr(k) for k in list(obj)[:12]) + (", ..." if len(obj) > 12 else "")
        return f"{reached} has no key {key!r}. Its keys: {keys or 'none'}."
    if isinstance(obj, (list, tuple)) and isinstance(key, int):
        return f"{reached} has no item {key}: it has {len(obj)}."
    noun = "attribute or key" if kind == "attr" else "key or attribute"
    return f"{reached} (a {type(obj).__name__}) has no {noun} {key!r}."
