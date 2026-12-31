"""
Choices that depend on a block's other fields.

A block can declare, beside its schema, a function that returns the values each
field may take, worked out from the fields already set:

    def choices(value: dict) -> dict:
        out = {"country": ["Canada", "United States"]}
        if value.get("country") == "Canada":
            out["province"] = ["AB", "BC", "MB", ...]
        return out

    app.register_block("_address", convert, schema=Address, choices=choices)

It is stored on the converter as `convert.ym_choices`. An editor asks for it as
fields change (the daemon's `choices` request) to offer only what fits, and a
render checks each value against it, so a value that no longer fits an earlier
one is an error that names the choices.

What the function returns, per field name:

    ["AB", "BC"]                       the values it may take
    [{"value": "AB", "label": "Alberta"}, ...]   with a label to show for each
    {"choices": [], "note": "Pick a country first"}   none yet, and why

For nested data, `tree_choices("places.yml")` (ymprint.choice_tree) is a
ready-made choices function.

A field it doesn't name is not narrowed: its schema alone applies. The function
may take a second argument, a ChoicesContext (the document's folder and the
project's root), to read choices from the project's files.
"""

from __future__ import annotations

import dataclasses
import inspect
import pathlib
from typing import Any, Callable, Mapping, Optional

from .choice_tree import ChoicesDataError, tree_choices  # noqa: F401 - part of this module's API
from .errors import BlockError

ChoicesFunction = Callable[..., Mapping[str, Any]]


@dataclasses.dataclass(frozen=True)
class ChoicesContext:
    """Where the block is: the document's folder, and its project's root (or None)."""

    base_dir: Optional[pathlib.Path] = None
    project_root: Optional[pathlib.Path] = None


@dataclasses.dataclass
class FieldChoices:
    """The values one field may take, each with the label to show, and a note when there are none."""

    values: list[Any]
    labels: list[str]
    note: Optional[str] = None

    def allows(self, value: Any) -> bool:
        return any(_same(value, v) for v in self.values)

    def as_json(self) -> dict:
        return {
            "choices": [{"value": v, "label": l} for v, l in zip(self.values, self.labels)],
            "note": self.note,
        }


def _same(a: Any, b: Any) -> bool:
    """A value matches a choice when equal, or when they read the same (`12` and "12")."""
    if a == b:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return False
    return str(a) == str(b)


def choices_function(convert: Any) -> Optional[ChoicesFunction]:
    """The block's choices function, or None (reading it imports a plugin's block)."""
    fn = getattr(convert, "ym_choices", None)
    return fn if callable(fn) else None


def _takes_context(fn: ChoicesFunction) -> bool:
    try:
        params = [
            p for p in inspect.signature(fn).parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
        ]
    except (TypeError, ValueError):
        return False
    return len(params) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in params)


def field_choices(block_key: str, fn: ChoicesFunction, value: Any,
                  where: Optional[ChoicesContext] = None,
                  fields: Optional[set[str]] = None) -> dict[str, FieldChoices]:
    """
    Returns {field: FieldChoices} from the block's choices function for 'value' (the
    block's mapping; anything else counts as no fields set). Raises BlockError when
    the function fails or returns something it can't read, or (given the block's
    'fields') names a field the block doesn't have.
    """
    current = dict(value) if isinstance(value, Mapping) else {}
    try:
        raw = fn(current, where or ChoicesContext()) if _takes_context(fn) else fn(current)
    except BlockError:
        raise
    except ChoicesDataError as exc:
        raise BlockError(block_key, f"Block {block_key!r}: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - the block's own code: reported for the author
        raise BlockError(
            block_key, f"Block {block_key!r}: its choices couldn't be worked out ({type(exc).__name__}: {exc})."
        ) from exc
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise BlockError(
            block_key,
            f"Block {block_key!r}: its choices function returned {type(raw).__name__}, "
            "not a mapping of field names to lists of choices.",
        )
    if fields is not None:
        unknown = [str(n) for n in raw if str(n) not in fields]
        if unknown:
            raise BlockError(
                block_key,
                f"Block {block_key!r}: its choices name {', '.join(map(repr, unknown))}, which "
                f"{'isn' if len(unknown) == 1 else 'aren'}'t among its fields ({', '.join(sorted(fields))}).",
            )
    return {str(name): _read_field(block_key, str(name), spec) for name, spec in raw.items()}


def schema_fields(convert: Any) -> Optional[set[str]]:
    """The field names of a block's schema (a pydantic model), or None when it has none."""
    try:
        schema = getattr(convert, "ym_schema", None)
    except Exception:  # noqa: BLE001 - a schema that can't be read is reported elsewhere
        return None
    names = getattr(schema, "model_fields", None)
    return set(names) if isinstance(names, Mapping) else None


def _read_field(block_key: str, name: str, spec: Any) -> FieldChoices:
    note = None
    if isinstance(spec, Mapping):
        note = spec.get("note")
        spec = spec.get("choices", [])
    if isinstance(spec, (str, bytes)) or not hasattr(spec, "__iter__"):
        raise BlockError(
            block_key,
            f"Block {block_key!r}: the choices for {name!r} are {spec!r}; they must be a list.",
        )
    values, labels = [], []
    for item in spec:
        if isinstance(item, Mapping) and "value" in item:
            values.append(item["value"])
            labels.append(str(item.get("label", item["value"])))
        else:
            values.append(item)
            labels.append(str(item))
    return FieldChoices(values, labels, None if note is None else str(note))


def check_choices(block_key: str, fn: ChoicesFunction, value: Any,
                  where: Optional[ChoicesContext] = None,
                  fields: Optional[set[str]] = None) -> None:
    """
    Raises BlockError when a field of 'value' holds something its choices don't
    allow, naming each such field and what it may be.
    """
    if not isinstance(value, Mapping):
        return
    found = field_choices(block_key, fn, value, where, fields)
    problems = []
    for name, allowed in found.items():
        if name not in value or value[name] is None or value[name] == "":
            continue  # not picked yet
        if allowed.allows(value[name]):
            continue
        if not allowed.values:
            why = f" {allowed.note.strip().rstrip('.')}." if allowed.note and allowed.note.strip() else ""
            problems.append(f"{name}: {value[name]!r} can't be chosen yet.{why}")
        else:
            problems.append(f"{name}: {value[name]!r} isn't one of its choices: {_list(allowed.labels)}.")
    if problems:
        raise BlockError(block_key, f"Block {block_key!r}: " + " ".join(problems))


def _list(labels: list[str], most: int = 12) -> str:
    shown = ", ".join(labels[:most])
    return shown + (f", and {len(labels) - most} more" if len(labels) > most else "")
