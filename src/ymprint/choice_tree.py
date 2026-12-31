"""
Ready-made choices from nested data: `tree_choices`.

The data alternates field names and their choices, with no other keys:

    country:
      Canada:
        region:
          British Columbia:
            city: [Vancouver, Victoria, Kelowna]
            business_unit: [Sales, Service, Rentals]
          Ontario:
            city: [Toronto, Ottawa]
      United States:
        region: ...

Under a field, each key is a choice (a list is choices with nothing under them).
Under a choice, each key is a field that depends on it, so a choice can have
several (`city` and `business_unit` above). A field's list is the choices under
whatever is picked above it. Until that is picked, it has none, and a note says
what to pick first. A field the picked branch doesn't list has none for it.

What the data holds is what gets written and shown. To store a short code and
show a name, pass `labels`: {field: {value: label}}, or a file of that mapping.

    app.register_block("_address", convert, schema=Address,
                       choices=tree_choices("places.yml", labels={"region": "regions.yml"}))

A file name is looked for in the project's root, then in the document's folder.
A file is read again whenever it changes. A partial gets the same with
`_choices:` (and `_choice_labels:`) in its front matter.
"""
from __future__ import annotations

import pathlib
from collections.abc import Mapping
from typing import Any, Callable, Optional, Union

Source = Union[str, pathlib.Path, Mapping]


class ChoicesDataError(ValueError):
    """The data for `tree_choices` isn't in the shape it reads, or can't be found."""


# --- reading and checking the data -------------------------------------------------------

def check_tree(data: Any, where: str = "the choices") -> dict:
    """'data' as {field: level}, or ChoicesDataError naming the first place it's wrong."""
    if not isinstance(data, Mapping) or not data:
        raise ChoicesDataError(
            f"{where} must be a mapping of field names to their choices, e.g. `country: [Canada, Mexico]`."
        )
    _check_fields(data, where, "", ())
    return dict(data)


def _check_fields(fields: Mapping, where: str, path: str, above: tuple) -> None:
    for name, level in fields.items():
        here = f"{path}.{name}" if path else str(name)
        if not isinstance(name, str) or not name.isidentifier():
            raise ChoicesDataError(f"{where}: {here!r} must be a field name (letters, digits and underscores).")
        if name in above:
            raise ChoicesDataError(f"{where}: {here} is under a choice of {name} itself.")
        if isinstance(level, (list, tuple)):
            for item in level:
                if isinstance(item, (Mapping, list, tuple)) or item is None:
                    raise ChoicesDataError(
                        f"{where}: {here} lists {item!r}. A list holds plain choices; "
                        "to put fields under a choice, write the choices as a mapping."
                    )
        elif isinstance(level, Mapping):
            for choice, node in level.items():
                if node is None or (isinstance(node, Mapping) and not node):
                    continue
                if not isinstance(node, Mapping):
                    raise ChoicesDataError(
                        f"{where}: {here}.{choice} must hold the fields under that choice "
                        f"(a mapping like `city: [...]`), or nothing; got {node!r}."
                    )
                _check_fields(node, where, f"{here}.{choice}", above + (name,))
        else:
            raise ChoicesDataError(f"{where}: {here} must hold its choices, as a list or a mapping; got {level!r}.")


def check_labels(data: Any, where: str) -> dict:
    """'data' as {value: label}, or ChoicesDataError."""
    if not isinstance(data, Mapping):
        raise ChoicesDataError(f"{where} must be a mapping of values to labels, e.g. `BC: British Columbia`.")
    for value, label in data.items():
        if isinstance(label, (Mapping, list, tuple)) or label is None:
            raise ChoicesDataError(f"{where}: the label for {value!r} must be text, got {label!r}.")
    return {value: str(label) for value, label in data.items()}


_files: dict[pathlib.Path, tuple[int, Any]] = {}


def _read(path: pathlib.Path, check: Callable[[Any, str], Any]) -> Any:
    """The checked contents of 'path', read again only when it changes."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        raise ChoicesDataError(f"Can't read {path}.") from None
    cached = _files.get(path)
    if cached is None or cached[0] != stamp:
        from .yaml_loader import load_yaml

        try:
            data = load_yaml(path)
        except Exception as exc:  # noqa: BLE001 - reported with the file's name
            raise ChoicesDataError(f"{path.name} isn't valid YAML ({exc}).") from None
        cached = (stamp, check(data, path.name))
        _files[path] = cached
    return cached[1]


def find_file(name: Union[str, pathlib.Path], context: Any) -> pathlib.Path:
    """'name' as is when absolute, else in the project's root, then the document's folder."""
    path = pathlib.Path(name).expanduser()
    if path.is_absolute():
        return path
    tried = []
    for folder in (getattr(context, "project_root", None), getattr(context, "base_dir", None)):
        if folder is None:
            continue
        candidate = pathlib.Path(folder) / path
        if candidate.is_file():
            return candidate
        tried.append(str(pathlib.Path(folder)))
    if not tried:
        raise ChoicesDataError(f"{name} can't be found: the document isn't in a folder or project.")
    raise ChoicesDataError(f"{name} wasn't found in {' or '.join(dict.fromkeys(tried))}.")


def _load(source: Any, context: Any, check: Callable[[Any, str], Any], where: str) -> Any:
    if isinstance(source, Mapping):
        return source  # checked when tree_choices was called
    return _read(find_file(source, context), check)


# --- working out the choices ----------------------------------------------------------------

def tree_choices(source: Source, *, labels: Optional[Mapping[str, Source]] = None) -> Callable[..., dict]:
    """
    A choices function (for `register_block(..., choices=...)`) that reads the
    nested data in 'source': a file name or path, or a mapping. 'labels' maps a
    field to {value: label} (or a file of it) for the list to show.
    """
    if isinstance(source, (Mapping, list, tuple)):
        source = check_tree(source)
    elif not isinstance(source, (str, pathlib.Path)):
        raise TypeError(f"tree_choices reads a file name or a mapping, not {type(source).__name__}.")
    label_sources: dict[str, Any] = {}
    for field, given in (labels or {}).items():
        if isinstance(given, Mapping):
            given = check_labels(given, f"the labels for {field}")
        elif not isinstance(given, (str, pathlib.Path)):
            raise TypeError(f"The labels for {field} are a file name or a mapping, not {type(given).__name__}.")
        label_sources[str(field)] = given

    def choices(value: dict, context: Any = None) -> dict:
        tree = _load(source, context, check_tree, "the choices")
        shown = {f: _load(s, context, check_labels, f"the labels for {f}") for f, s in label_sources.items()}
        out: dict[str, Any] = {}
        _offer(tree, value if isinstance(value, Mapping) else {}, shown, out, _children(tree))
        return out

    choices.ym_tree = source  # what it reads, for tools
    return choices


def _offer(fields: Mapping, value: Mapping, shown: dict, out: dict, children: dict) -> None:
    """
    Fills 'out' for 'fields' (all under picked choices) and whatever is under them.
    'children' is {field: {child field: [its levels]}} over the whole tree, so a
    field the picked branch lacks still gets "none".
    """
    for name, level in fields.items():
        if name in out:
            continue
        items = list(level.items()) if isinstance(level, Mapping) else [(v, None) for v in level]
        labels = shown.get(name, {})
        out[name] = [{"value": choice, "label": _label(labels, choice)} for choice, _ in items]
        picked = value.get(name)
        node = next((n for c, n in items if picked is not None and _same(picked, c)), _MISSING)
        if node is _MISSING:
            _blocked(level, [name], out)
            continue
        if node:
            _offer(node, value, shown, out, children)
        # Fields other choices of this one have, but the picked one doesn't.
        none = f"There are none for {_label(labels, picked)}."
        for other, subs in children.get(name, {}).items():
            if other not in out:
                out[other] = {"choices": [], "note": none}
                _blocked(_merge(subs), [], out, none)


_MISSING = object()


def _children(fields: Mapping, found: Optional[dict] = None) -> dict:
    """{field: {child field: [its levels]}} for every field in the tree."""
    found = {} if found is None else found
    for name, level in fields.items():
        mine = found.setdefault(name, {})
        for child, subs in _under(level).items():
            mine.setdefault(child, []).extend(subs)
        if isinstance(level, Mapping):
            for node in level.values():
                if isinstance(node, Mapping):
                    _children(node, found)
    return found


def _under(level: Any) -> dict[str, list]:
    """{field: [its levels]} for the fields directly under any choice of 'level'."""
    found: dict[str, list] = {}
    if isinstance(level, Mapping):
        for node in level.values():
            if isinstance(node, Mapping):
                for name, sub in node.items():
                    found.setdefault(name, []).append(sub)
    return found


def _blocked(level: Any, unpicked: list[str], out: dict, note: Optional[str] = None) -> None:
    """
    No choices for the fields under 'level' (and theirs): until 'unpicked' are
    picked, or for the reason 'note' gives.
    """
    for name, subs in _under(level).items():
        if name in out:
            continue
        out[name] = {"choices": [], "note": note or _pick_first(unpicked)}
        _blocked(_merge(subs), unpicked + [name], out, note)


def _merge(levels: list) -> dict:
    """The choices of several levels of one field, as one level."""
    merged: dict = {}
    for level in levels:
        if isinstance(level, Mapping):
            merged.update(level)
    return merged


def _pick_first(names: list[str]) -> str:
    words = [n.replace("_", " ") for n in names]
    if len(words) == 1:
        return f"Pick the {words[0]} first."
    return "Pick the " + ", then the ".join(words) + "."


def _label(labels: dict, value: Any) -> str:
    for key, label in labels.items():
        if _same(value, key):
            return label
    return str(value)


def _same(a: Any, b: Any) -> bool:
    from .choices import _same as same

    return same(a, b)
