"""
`{{ }}` templates in a block's text fields.

Once a block's value has been checked against its schema, every field whose type
is text (`str`, or a list or mapping of `str`, or a model's such fields) is
rendered as a Jinja template with the document's variables, as a paragraph is. A
field marked `Verbatim` is left as it is written: code, and text the block
renders itself.

A block with no declared schema gets its value as written: ymprint can't tell
which of its strings are text.
"""

from __future__ import annotations

import types
import typing
from collections.abc import Mapping
from typing import Annotated, Any, Callable, Union, get_args, get_origin

from pydantic import BaseModel


class Verbatim:
    """
    Marks a text field whose `{{ }}` are not rendered: `Annotated[str, Verbatim()]`.
    For code (where `{{` means something else) and text the block renders itself.
    """

    def __repr__(self) -> str:
        return "Verbatim()"


Render = Callable[[str], str]
_UNIONS = (Union, types.UnionType)


def render_text_fields(value: Any, annotation: Any, render: Render, metadata: tuple = ()) -> Any:
    """
    'value' (already validated against 'annotation') with its text rendered by
    'render': each string the annotation types as `str`, wherever it is.
    """
    if any(isinstance(m, Verbatim) or m is Verbatim for m in metadata):
        return value
    origin = get_origin(annotation)
    if origin is Annotated:
        base, *extra = get_args(annotation)
        return render_text_fields(value, base, render, (*metadata, *extra))
    if isinstance(value, BaseModel):
        return _model(value, render)
    if origin in _UNIONS:
        arm = _arm(value, get_args(annotation))
        return value if arm is None else render_text_fields(value, arm, render)
    if isinstance(value, str):
        return render(value) if annotation is str and "{" in value else value
    if isinstance(value, list) and origin in (list, typing.List):
        (item,) = get_args(annotation) or (Any,)
        new = [render_text_fields(v, item, render) for v in value]
        return value if all(a is b for a, b in zip(new, value)) else new
    if isinstance(value, dict) and origin in (dict, typing.Dict, Mapping):
        _key, item = get_args(annotation) or (Any, Any)
        new = {k: render_text_fields(v, item, render) for k, v in value.items()}
        return value if all(new[k] is v for k, v in value.items()) else new
    return value


def _model(model: BaseModel, render: Render) -> BaseModel:
    updates = {}
    for name, field in type(model).model_fields.items():
        old = getattr(model, name)
        new = render_text_fields(old, field.annotation, render, tuple(field.metadata))
        if new is not old:
            updates[name] = new
    return model.model_copy(update=updates) if updates else model


def _arm(value: Any, arms: tuple) -> Any:
    """The arm of a union that 'value' was validated as, by its Python type."""
    for arm in arms:
        base = arm
        while get_origin(base) is Annotated:
            base = get_args(base)[0]
        target = get_origin(base) or base
        if target is Any:
            continue
        if isinstance(target, type) and isinstance(value, target):
            return arm
    return None
