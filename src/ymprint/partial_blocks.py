"""
Blocks made from partials. A partial's `_vars` become the block's fields, and its
content is what the block renders:

    # partials/beam_check.yml
    # Bending check for a simply supported beam.
    _vars:
      span: 6.0   # m, the clear span
      w: ~        # kN/m, the factored load (no default: required)
    _content:
      - ...

    # the project config
    _data:
      beam_check: partials/beam_check.yml
    _blocks:
      _beamcheck: beam_check

    # a document
    - _beamcheck_b1: {span: 7.5, w: 14.2}
    - "{{ b1.M_f }}"

A block runs the partial as a scoped `_include` does: in a copy of the document's
variables. With an id (`_beamcheck_b1`), what the partial creates is put in
`_vars[b1]`; without one, it is dropped. `vars:` takes the parameters from a
mapping, as `_include`'s does; values written beside it win.

Each `_vars` name is a field: its default is the field's default (`~` makes the
field required), its comment the field's description, and the comment at the top
of the partial the block's description. Values aren't checked against the
default's type, so a `$var` holding a units quantity or a mapping still works; the
JSON Schema carries the type for editors. An unknown name is an error.

Outside a project config, `partial_block(path)` makes the same converter, for a
plugin package or an application to register:

    beam_check = partial_block(files("my_package") / "beam_check.yml")
"""
from __future__ import annotations

import pathlib
from collections.abc import Mapping
from importlib.resources.abc import Traversable
from typing import Annotated, Any, Iterable, Optional

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, create_model, model_validator

from .errors import BlockError, YmprintAuthoringError

BLOCKS_KEY = "_blocks"
VARS_OPTION = "vars"

_JSON_TYPES = {bool: "boolean", int: "integer", float: "number", str: "string", list: "array", dict: "object"}


class PartialBlockError(YmprintAuthoringError):
    """A `_blocks` entry is invalid, or a partial can't be used as a block."""


def block_model(info, code: str) -> type[BaseModel]:
    """
    The pydantic model of a block made from the partial 'info' describes (from
    ymprint.partials.describe): one field per `_vars` name, plus `vars`.
    """
    names = [p.name for p in info.params]
    if VARS_OPTION in names:
        raise PartialBlockError(
            f"{info.path.name} has a parameter named `{VARS_OPTION}`, which a block made from it "
            f"keeps for a mapping of parameters. Rename the parameter to use {info.path.name} as {code}."
        )
    bad = [n for n in names if not n.isidentifier()]
    if bad:
        raise PartialBlockError(
            f"{info.path.name} has `_vars` names that aren't valid field names ({', '.join(map(repr, bad))})."
        )
    fields: dict[str, Any] = {}
    for param in info.params:
        shown: dict[str, Any] = {}
        kind = _JSON_TYPES.get(type(param.default))
        if kind:
            shown["type"] = kind
        if param.note:
            shown["description"] = param.note
        if param.default is None:
            fields[param.name] = (Annotated[Any, WithJsonSchema(shown)], ...)
        else:
            shown["default"] = param.default
            fields[param.name] = (Annotated[Any, WithJsonSchema(shown)], param.default)
    fields[VARS_OPTION] = (
        Annotated[Optional[Mapping], WithJsonSchema({
            "type": "object",
            "description": "A mapping (usually a $variable) to take the parameters from; values written beside it win.",
        })],
        Field(default=None, exclude=True),
    )
    description = info.about or f"The partial {info.path.name}, as a block."
    if names:
        description += f" Parameters: {', '.join(names)}."
    return create_model(
        f"Block{code}",
        __config__=ConfigDict(extra="forbid", title=code, json_schema_extra={"description": description}),
        __validators__={"_merge": model_validator(mode="before")(_merge_vars(names))},
        **fields,
    )


def _merge_vars(names: list[str]):
    """A before-validator: an empty value is no values, and `vars` fills names not written beside it."""

    def merge(cls, data: Any) -> Any:
        if data is None:
            return {}
        if isinstance(data, dict) and isinstance(data.get(VARS_OPTION), Mapping):
            source = data[VARS_OPTION]
            return {**{n: source[n] for n in names if n in source}, **data}
        return data

    return classmethod(merge)


class PartialBlock:
    """
    A block converter that renders a partial. 'source' is the partial's path, or
    (from a project's `_blocks`) its `_data` name, resolved when the block is used.
    The model is read from the partial again whenever the file changes, so a live
    session follows edits to it.
    """

    def __init__(self, code: str, path: Optional[pathlib.Path] = None, *, data_name: Optional[str] = None,
                 catalog=None, where: str = ""):
        self.code = code
        self.path = path
        self.data_name = data_name
        self.catalog = catalog
        self.where = where
        self._model: Optional[type[BaseModel]] = None
        self._stamp: Any = None
        self._error: Optional[str] = None
        self._choices: Any = None
        self._choices_stamp: Any = None

    # --- where the partial is ---------------------------------------------------

    def partial_path(self) -> pathlib.Path:
        """The partial's file, without recording a read (the render records it)."""
        if self.path is not None:
            return self.path
        catalog = self.catalog
        if catalog is None or self.data_name not in catalog:
            known = ", ".join(sorted(catalog.names())) if catalog is not None else ""
            raise PartialBlockError(
                f"{self.where} makes {self.code} from {self.data_name!r}, which isn't a `_data` name"
                + (f" (declared: {known})." if known else ".")
            )
        source = catalog.get_source(self.data_name)
        if source.producers:
            raise PartialBlockError(
                f"{self.where} makes {self.code} from {self.data_name!r}, which is data another document "
                "exports (its `_data` entry has `from:`), not a partial."
            )
        return source.files()[0]

    # --- the model ---------------------------------------------------------------

    @property
    def ym_schema(self) -> type[BaseModel]:
        from .partials import describe

        path = self.partial_path()
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            raise PartialBlockError(f"{self.code} is made from {path}, which does not exist.") from None
        if self._model is None or stamp != self._stamp:
            known = set(self.catalog.names()) if self.catalog is not None else set()
            self._model = block_model(describe(path, known=known), self.code)
            self._stamp = stamp
        return self._model

    @property
    def ym_choices(self):
        """
        The choices function from the partial's `_choices` (and `_choices_labels`),
        or None when it has none. Read again whenever the partial changes.
        """
        try:
            path = self.partial_path()
            stamp = path.stat().st_mtime_ns
        except (PartialBlockError, OSError):
            return None
        if stamp != self._choices_stamp:
            self._choices = partial_choices(path)
            self._choices_stamp = stamp
        return self._choices

    @property
    def __doc__(self) -> str:  # read by the schema, when the model has no description
        return f"{self.code}: a block made from a partial."

    # --- rendering ---------------------------------------------------------------

    def __call__(self, block_key: str, value: Any, context: dict) -> list:
        from .blocks import section
        from .blocks.registry import parse_block_key
        from .includes import include_partial, resolve_partial

        _, block_id = parse_block_key(block_key) or (self.code, None)
        if block_id is not None and not block_id.isidentifier():
            raise BlockError(
                block_key,
                f"the id {block_id!r} becomes the name of the block's results, so it must be a valid "
                f"variable name, e.g. {self.code}_b{block_id}." if block_id[:1].isdigit() else
                f"the id {block_id!r} becomes the name of the block's results, so it must be a valid variable name.",
            )
        if self.data_name is not None:
            path = resolve_partial(block_key, self.data_name, context)
        else:
            path = self.path
            context["data"].record_file(path)
        if isinstance(value, BaseModel):
            parameters = value.model_dump(exclude_unset=True, exclude={VARS_OPTION})
        else:  # a converter called directly, without validation
            parameters = dict(value or {})
        where = section(context)
        return include_partial(
            block_key, path, parameters, context, where["level"], where["text_style"], False,
            namespace=block_id, scoped=True,
        )

    def __repr__(self) -> str:
        return f"PartialBlock({self.code!r}, {str(self.path or self.data_name)!r})"


def partial_choices(path: pathlib.Path):
    """
    A choices function from the partial at 'path': `_choices` is nested data
    (ymprint.choice_tree) or a file of it, and `_choices_labels` maps fields to
    {value: label} or files of it. File names are relative to the partial. None
    when the partial has no `_choices`. A `_choices` that can't be read gives a
    function that reports why, so the block says so where it's used.
    """
    from .choice_tree import ChoicesDataError, tree_choices
    from .yaml_loader import load_yaml

    try:
        front = load_yaml(path)
    except Exception:  # noqa: BLE001 - reported when the partial is rendered
        return None
    if not isinstance(front, Mapping) or ("_choices" not in front and "_choices_labels" not in front):
        return None

    def relative(source: Any) -> Any:
        return (path.parent / source).resolve() if isinstance(source, str) else source

    try:
        if "_choices" not in front:
            raise ChoicesDataError(f"{path.name} has `_choices_labels` but no `_choices` for them to label.")
        source = front["_choices"]
        if not isinstance(source, (str, Mapping)):
            raise ChoicesDataError(
                f"`_choices` in {path.name} must be nested choices (a mapping) or the name of a file of them."
            )
        labels = front.get("_choices_labels") or {}
        if not isinstance(labels, Mapping):
            raise ChoicesDataError(
                f"`_choices_labels` in {path.name} must map fields to labels (a mapping) or to a file of them."
            )
        where = f"`_choices` in {path.name}"
        if isinstance(source, Mapping):
            from .choice_tree import check_tree

            source = check_tree(source, where)
        bad = [f for f, given in labels.items() if not isinstance(given, (str, Mapping))]
        if bad:
            raise ChoicesDataError(
                f"`_choices_labels` in {path.name}: {bad[0]} must be a mapping of values to labels, or a file of one."
            )
        return tree_choices(relative(source), labels={str(f): relative(g) for f, g in labels.items()})
    except ChoicesDataError as exc:
        error = exc

        def failing(value, context=None):
            raise error

        return failing


def partial_block(path: str | pathlib.Path | Traversable, *, code: str = "_partial") -> PartialBlock:
    """
    A block converter that renders the partial at 'path', for
    `BlockRegistry.register` or a plugin's `ymprint.blocks` entry point. 'code' is
    used in messages. A partial inside a zipped package is extracted to a
    temporary file first.
    """
    if not isinstance(path, (str, pathlib.Path)):
        from importlib.resources import as_file

        # Kept open for the process: the block reads it at every render.
        path = as_file(path).__enter__()
    path = pathlib.Path(path).resolve()
    if path.suffix.lower() not in (".yml", ".yaml"):
        raise PartialBlockError(f"A block is made from a .yml or .yaml partial, got {path}.")
    return PartialBlock(code, path)


# --- `_blocks` in the project config ---------------------------------------------------

def config_blocks(config_paths: Iterable[pathlib.Path], catalog) -> dict[str, PartialBlock]:
    """
    {code: converter} for the `_blocks` of every config layer, a higher layer
    winning for the same code. A partial is resolved through 'catalog' when the
    block is used (or its schema read), so a missing one fails only the documents
    that use it.
    """
    from .blocks.registry import BLOCK_CODE_PATTERN, RESERVED_CODES
    from .data_sources import config_declarations

    found: dict[str, PartialBlock] = {}
    for section, path in config_declarations(config_paths, BLOCKS_KEY):
        where = f"`{BLOCKS_KEY}` in {path.name}"
        if not isinstance(section, dict):
            raise PartialBlockError(f"{where} must map block codes to partials' `_data` names, e.g. `_beamcheck: beam_check`.")
        for code, name in section.items():
            if not isinstance(code, str) or not BLOCK_CODE_PATTERN.match(code):
                raise PartialBlockError(
                    f"{where}: {code!r} isn't a block code. A code is an underscore and letters and digits, "
                    "e.g. `_beamcheck`; a second underscore would start the block's id."
                )
            if code in RESERVED_CODES:
                raise PartialBlockError(f"{where}: {code} is one of ymprint's own keys. Choose another code.")
            if not (isinstance(name, str) and name.isidentifier()):
                raise PartialBlockError(f"{where}: {code} must name a partial by its `_data` name, got {name!r}.")
            found[code] = PartialBlock(code, data_name=name, catalog=catalog, where=where)
    return found


def with_config_blocks(registry, config_paths: Iterable[pathlib.Path], catalog):
    """'registry', or a copy of it with the config's partial blocks added."""
    blocks = config_blocks(config_paths, catalog)
    if not blocks:
        return registry
    clashes = sorted(code for code in blocks if code in registry)
    if clashes:
        where = blocks[clashes[0]].where
        raise PartialBlockError(
            f"{where}: {', '.join(clashes)} {'is' if len(clashes) == 1 else 'are'} already a block "
            "(built in, or from an installed plugin). Choose another code."
        )
    extended = registry.copy()
    for code, convert in blocks.items():
        extended.register(code, convert)
    return extended


def project_blocks(root: pathlib.Path) -> dict[str, PartialBlock]:
    """The partial blocks of the project at (or above) 'root', for the schema and editors."""
    from .config.config_loaders import locate_config_file
    from .partials import catalog_for

    root = pathlib.Path(root).resolve()
    config = locate_config_file(root if root.is_dir() else root.parent)
    if config is None:
        return {}
    try:
        return config_blocks([config], catalog_for(root))
    except PartialBlockError:
        return {}
