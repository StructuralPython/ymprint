"""
Block value schemas, and a JSON Schema for a ymprint document.

A block declares the shape of its value with a schema, a Pydantic model or any
type Pydantic validates (a TypedDict, a dataclass, ``Literal[...]``):

    @app.block("_beam", schema=BeamParams)
    def beam_block(block_key, block_value: BeamParams, context): ...

or, for a plugin without an application at hand, as an attribute on the
converter (as with ``convert.raw_value = True``):

    beam_block.ym_schema = BeamParams

ymprint then validates every value against the schema, after ``$var``
substitution, and passes the converter the validated value.

The set of blocks is dynamic (built-ins, installed plugins, an application's own
blocks), so the document schema is generated from a live application, in the
environment it renders in: ``Ymprint.json_schema()``, or ``ym schema``. Each
block's value schema comes from, best first:

    declared     the block's ``ym_schema``
    help_texts   ymprint's help texts (built-ins without a schema; permissive)
    docstring    a description only; the value is unconstrained
    load_failed  a plugin that failed to import; the description says why
"""
from __future__ import annotations

import inspect
import json
import os
import pathlib
import re
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter, ValidationError
from ruamel.yaml import YAML

from .errors import BlockError, YmprintAuthoringError
from .variables import PATTERN as VAR_PATTERN

if TYPE_CHECKING:
    from .app import Ymprint
    from .partials import PartialInfo

DIALECT = "https://json-schema.org/draft/2020-12/schema"

# A `$name` reference to a document variable. Any value in a block may be one; the
# real value is the variable's Python object, substituted at render time.
VAR_REF = {"type": "string", "pattern": VAR_PATTERN, "description": "A $variable reference (or a path into one: $beam.span)."}

_adapters: dict[Any, TypeAdapter] = {}


def _adapter(schema: Any) -> TypeAdapter:
    if isinstance(schema, TypeAdapter):
        return schema
    try:
        adapter = _adapters.get(schema)
    except TypeError:  # unhashable, e.g. Annotated with a list in it
        return TypeAdapter(schema)
    if adapter is None:
        adapter = _adapters[schema] = TypeAdapter(schema)
    return adapter


# --- validating a block's value at render time ------------------------------------


def validate_block_value(block_key: str, schema: Any, value: Any) -> Any:
    """
    Returns 'value' validated against the block's 'schema' (a model instance for a
    model). Raises BlockError listing each problem, by field, for the author.
    """
    try:
        return _adapter(schema).validate_python(value)
    except ValidationError as exc:
        raise BlockError(block_key, _explain(block_key, exc, _model_names(schema))) from None


def _model_names(schema: Any) -> set[str]:
    """The models a schema is made of: pydantic names a union's branches after them."""
    try:
        return set(_adapter(schema).json_schema().get("$defs", {})) | {getattr(schema, "__name__", "")}
    except Exception:  # noqa: BLE001 - only for nicer messages
        return set()


# A union branch that isn't a model: list[Joists], bool, str, function-after[...]...
_BRANCH = re.compile(r"^(list|dict|set|tuple|bool|str|int|float|none|literal|function-\w+|nullable)(\[.*\])?$")


def _union_noise(errors: list, models: set[str]) -> list:
    """
    pydantic's errors with a union's branch names taken out of each path, and
    without the other branches' type errors when one branch's errors are about
    the keys inside it: `joists: {spacng: 16 in}` is one mistake in the mapping,
    not also "joists.list[Joists]: Input should be a valid list".
    """
    def branch(part):
        return isinstance(part, str) and (part in models or bool(_BRANCH.match(part)))
    cleaned = [{**e, "loc": tuple(p for p in e["loc"] if not branch(p)), "_branched": any(branch(p) for p in e["loc"])}
               for e in errors]
    deep = {e["loc"][:1] for e in cleaned if len(e["loc"]) > 1 and e["_branched"]}
    out, seen = [], set()
    for e in cleaned:
        if e["_branched"] and len(e["loc"]) <= 1 and e["loc"][:1] in deep:
            continue
        sig = (e["loc"], e["msg"])
        if sig not in seen:
            seen.add(sig)
            out.append(e)
    return out


def _explain(block_key: str, exc: ValidationError, models: set[str] = frozenset()) -> str:
    lines = []
    for err in _union_noise(exc.errors(include_url=False), set(models)):
        where = ".".join(str(part) for part in err["loc"]) or "the value"
        message = err["msg"].removeprefix("Value error, ")
        line = f"  - {where}: {message}"
        if err["type"] not in ("missing", "extra_forbidden") and _is_shown(err.get("input")):
            line += f" (got {_short(err['input'])})"
        lines.append(line)
    problems = "problem" if len(lines) == 1 else "problems"
    return f"Block {block_key!r} has {len(lines)} {problems} in its value:\n" + "\n".join(lines)


def _is_shown(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + "..."


# --- a block's value schema --------------------------------------------------------


def _to_schema(schema: Any, prefix: str, defs: dict) -> dict:
    """JSON Schema for 'schema', its $defs hoisted into 'defs' under 'prefix'."""
    out = _adapter(schema).json_schema(ref_template=f"#/$defs/{prefix}.{{model}}")
    for name, sub in out.pop("$defs", {}).items():
        defs[f"{prefix}.{name}"] = sub
    return out


def _from_help_texts(code: str) -> dict | None:
    """
    A permissive schema from HELP_TEXTS. It names the keys and which are required,
    but has no `type`, so a bare value (`_p: text`) still passes and only a mapping
    is checked. The fields' types are unknown, so none are claimed.
    """
    from .blocks.help_texts import HELP_TEXTS

    entry = HELP_TEXTS.get(code)
    if entry is None or entry.get("kind") != "block":
        return None
    schema: dict[str, Any] = {"description": entry["summary"]}
    if entry.get("keys"):
        schema["properties"] = {name: {"description": meaning} for name, meaning in entry["keys"]}
        required = [n for n, m in entry["keys"] if m.startswith("Required") and n.isidentifier()]
        if required:
            schema["required"] = required
    try:
        example = YAML(typ="safe").load(entry.get("example") or "")
        value = example.get(code) if isinstance(example, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            schema["type"] = "number"
    except Exception:
        pass
    return schema


def block_value_schema(code: str, convert: Any, defs: dict) -> tuple[dict, str]:
    """Returns (JSON Schema of the block's value, where it came from)."""
    from .plugins import LazyBlock

    if isinstance(convert, LazyBlock):
        try:
            convert = convert.load()  # imports the plugin
        except BlockError as err:  # a broken plugin must not take the whole schema down
            return {"description": str(err)}, "load_failed"

    try:
        declared = getattr(convert, "ym_schema", None)
    except YmprintAuthoringError as err:  # a block made from a partial that can't be read
        return {"description": str(err)}, "load_failed"
    if declared is not None:
        schema = _to_schema(declared, code, defs)
        doc = inspect.getdoc(convert)
        if doc and "description" not in schema:
            schema["description"] = doc
        if getattr(convert, "ym_choices", None) is not None:
            # An editor asks the daemon for this block's choices as its fields change.
            schema["x-ym-choices"] = True
        partial = getattr(convert, "partial_path", None)
        if callable(partial):
            schema["x-ym-partial"] = str(partial())
            if not schema.get("required"):
                # `- _beamcheck_b1:` with nothing under it takes every default.
                schema["type"] = ["object", "null"]
            return schema, "partial"
        return schema, "declared"

    scraped = _from_help_texts(code)
    if scraped is not None:
        return scraped, "help_texts"

    doc = inspect.getdoc(convert)
    return ({"description": doc} if doc else {}), ("docstring" if doc else "none")


# --- $var, null, and error messages an editor can show ---------------------------------
#
# A value that may be a `$var` could be `anyOf: [the real schema, a $var string]`, but
# then a wrong value fails both branches, and an editor reports the one it likes best:
# for `span: six`, "'six' does not match '^\$+...'". So the shortcuts are an `if`
# instead: a `$var` (or a null, for an optional field) is accepted outright, and
# anything else is checked against the real schema alone, whose error is the one shown:
# "'six' is not of type 'number'".

_MAPS = ("properties", "patternProperties", "$defs")
_BRANCHES = ("anyOf", "oneOf", "allOf")
_ONE = ("items", "additionalProperties", "not")
_HOIST = ("title", "description", "default", "examples", "deprecated", "x-ym-partial", "x-ym-choices")
_NULL = {"type": "null"}


def _takes_text(schema: dict) -> bool:
    """Whether 'schema' accepts any string, so a `$var` passes it already."""
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    if "string" in kinds and not any(k in schema for k in ("enum", "const", "pattern", "format")):
        return True
    if any(_takes_text(b) for key in ("anyOf", "oneOf") for b in schema.get(key, [])):
        return True
    return any(isinstance(schema.get(k), dict) and _takes_text(schema[k]) for k in ("then", "else"))


def _is_value(schema: dict) -> bool:
    """Whether 'schema' constrains a value (not just structure, or a bare $ref)."""
    return any(k in schema for k in ("type", "enum", "const", "anyOf", "oneOf", "if"))


def for_editors(schema: Any, *, shortcut: bool = True) -> Any:
    """
    Returns 'schema' with every value that isn't free text also allowed to be a
    `$var` (which ymprint substitutes before the block sees it), and every optional
    value's null made a shortcut too, both as `if`s so that a wrong value gets one
    clear error. 'shortcut' False leaves this level as it is (a union's branches).
    """
    if not isinstance(schema, dict):
        return schema
    out = dict(schema)
    for key in _MAPS:
        if key in out:
            out[key] = {name: for_editors(sub) for name, sub in out[key].items()}
    for key in _ONE:
        if isinstance(out.get(key), dict):
            out[key] = for_editors(out[key])
    if "prefixItems" in out:
        out["prefixItems"] = [for_editors(sub) for sub in out["prefixItems"]]
    for key in _BRANCHES:
        if key in out:
            out[key] = [for_editors(sub, shortcut=False) for sub in out[key]]
    for key in ("then", "else"):  # the cases of a type dispatch, like a union's branches
        if isinstance(out.get(key), dict):
            out[key] = for_editors(out[key], shortcut=False)
    if not shortcut or not _is_value(out):
        return out

    shortcuts = []
    branches = out.get("anyOf")
    if branches and _NULL in branches and "type" not in out:
        rest = [b for b in branches if b != _NULL]
        del out["anyOf"]
        if len(rest) == 1:
            out = {**out, **rest[0]}
        else:
            out["anyOf"] = rest
        shortcuts.append(_NULL)
    if not _takes_text(out):
        shortcuts.append(VAR_REF)
    if not shortcuts:
        return out
    wrapper = {k: out.pop(k) for k in _HOIST if k in out}
    wrapper |= {"if": shortcuts[0] if len(shortcuts) == 1 else {"anyOf": shortcuts}, "then": True, "else": out}
    return wrapper


def by_type(cases: list[dict]) -> dict:
    """
    One schema from alternatives that differ in JSON type, as `if`s on the type, so
    a value is checked against its own case only: a mistake inside a mapping is
    reported as itself, not as "not valid under any of the given schemas".
    The last case is the fallback.
    """
    *first, last = cases
    if not first:
        return last
    case = first[0]
    kind = case["type"]
    return {"if": {"type": kind}, "then": case, "else": by_type(first[1:] + [last])}


accept_vars = for_editors  # its first name


def _partial(schema: Any) -> Any:
    """Drops `required` everywhere: front matter overlays the layered config."""
    if isinstance(schema, dict):
        return {k: _partial(v) for k, v in schema.items() if k != "required"}
    if isinstance(schema, list):
        return [_partial(v) for v in schema]
    return schema


# --- the document ----------------------------------------------------------------------

# Structural keys: handled by the story builder, not registered blocks.
STRUCTURAL = ("_ul", "_ol", "_include", "_conditional", "_textstyle", "_slide", "_frame", "_content")
# Keys only meaningful at the top of a document.
FRONT_MATTER = ("_vars", "_doc", "_style", "_tablestyle", "_data", "_export", "_choices", "_choices_labels")


def document_schema(
    app: "Ymprint", sources: dict[str, str] | None = None, partials: dict[str, "PartialInfo"] | None = None,
    fonts: list[str] | None = None, blocks: dict[str, Any] | None = None,
) -> dict:
    """
    Returns a JSON Schema (draft 2020-12) for 'app's documents. If 'sources' is
    given, it is filled with {block code: where its value schema came from}.
    'partials' ({`_data` name: what ymprint.partials.describe read}) are a
    project's partials: `_include` then suggests their names, and each one's
    `with:` parameters, with their notes and defaults. 'fonts' are the font names
    suggested wherever a font is named (default: the bundled and standard PDF
    fonts; see ymprint.fonts.schema_font_names); any other name is still valid.

    The grammar: a key that is not a block is a heading, whose content is any
    node (text, a list of nodes, a mapping). A key that starts with an underscore
    must be a known block or structural key: ymprint renders an unknown one, such
    as a typo, as a heading (with a warning), so the schema flags it.

    'blocks' ({code: converter}) are a project's own blocks, made from partials
    (see ymprint.partial_blocks.project_blocks). One that clashes with the app's is
    left out, as the render refuses it.
    """
    from .config import DocConfig, TableStyle
    registry = app.render_blocks()
    for code, convert in (blocks or {}).items():
        if code not in registry:
            registry.register(code, convert)
    codes = sorted(registry.codes())
    defs: dict[str, Any] = {}
    blocks: dict[str, Any] = {}
    for code in codes:
        schema, source = block_value_schema(code, registry.get(code), defs)
        blocks[f"block{code}"] = schema
        if sources is not None:
            sources[code] = source

    node_ref = {"$ref": "#/$defs/node"}
    front = {
        "_doc": _partial(_to_schema(DocConfig, "doc", defs)),
        "_tablestyle": _partial(_to_schema(TableStyle, "tablestyle", defs)),
        "_style": style_schema(defs),
        "_vars": {"type": "object", "description": "Document variables, used as {{name}} and $name."},
        "_data": {"type": "object", "description": "Named data sources."},
        "_export": {"type": "object", "description": "Values exported from the document."},
        "_choices": {
            "type": ["object", "string"],
            "description": "In a partial used as a block: the values its fields may take, as nested data "
                           "(field, then its choices, then the fields under each choice) or a file of it.",
        },
        "_choices_labels": {
            "type": "object",
            "description": "In a partial with `_choices`: labels to show, as {field: {value: label}} "
                           "or {field: file}.",
        },
    }

    path_schema = _partial_path(partials or {})
    include_mapping: dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": path_schema,
            "with": {"type": "object", "description": "Values for the partial's parameters, over `vars`."},
            "vars": by_type([
                {"type": "object"},
                VAR_REF,
            ]) | {"description": "A mapping (usually a $variable) to take the partial's parameters from, over its `_vars` defaults."},
            "namespace": {"type": "string", "description": "Run the partial in its own scope; its results go under this name."},
        },
        "required": ["path"],
        "additionalProperties": False,
    }
    if partials:
        include_mapping["allOf"] = [_with_for(name, info) for name, info in sorted(partials.items())]

    conditional_mapping: dict[str, Any] = {
        "type": "object",
        "description": "Shows `content` when `condition` holds, else `else` (if given).",
        "properties": {
            "condition": by_type([
                {"type": "string", "description": "An expression over the document's variables, with bare names: "
                 "and/or/not, in, comparisons, arithmetic, attributes, indexing and unit literals "
                 "(span > 6 m and kind == \"beam\"). No function calls."},
                {"type": "boolean"},
            ]),
            "content": node_ref | {"description": "What to show when the condition holds."},
            "else": node_ref | {"description": "What to show when it doesn't. Default: nothing."},
        },
        "required": ["condition", "content"],
        "additionalProperties": False,
    }

    def mapping(root: bool) -> dict:
        patterns: dict[str, Any] = {
            # The items, or a $variable holding them (computed at render time).
            r"^_(ul|ol)(_.+)?$": by_type([{"type": "array", "items": node_ref}, VAR_REF]),
            # `_include: partial` or `_include: {path: partial, with: {...}}`
            r"^_include(_.+)?$": by_type([include_mapping, path_schema]),
            r"^_conditional(_.+)?$": conditional_mapping,
        }
        for code in codes:
            patterns[f"^{code}(_.+)?$"] = {"$ref": f"#/$defs/block{code}"}
        names = [c[1:] for c in (*codes, *STRUCTURAL)]
        allowed = f"^_({'|'.join(names)})(_.+)?$"
        properties: dict[str, Any] = {"_textstyle": {"type": "string"}}
        if root:
            properties |= front
            allowed = f"^(_({'|'.join(names)})(_.+)?|{'|'.join(FRONT_MATTER)})$"
        return {
            "type": "object",
            "properties": properties,
            "patternProperties": patterns,
            # A key starting with an underscore must be a block or a structural key.
            "propertyNames": {
                "if": {"pattern": "^_"},
                "then": {
                    "pattern": allowed,
                    "patternErrorMessage": (  # VS Code shows this instead of the pattern
                        "Not a block or document key: ymprint would render it as a heading. "
                        f"Blocks: {', '.join(codes)}."
                    ),
                },
            },
            "additionalProperties": node_ref,
        }

    # Text and table styles overlay the layered config: no field is required.
    for name in list(defs):
        if name.split(".")[0] in ("style", "tablestyle", "fonts"):
            defs[name] = _partial(defs[name])

    # Block values may hold $vars; front matter (doc., style., tablestyle.) may not.
    block_defs = {name for name in defs if name.split(".")[0] in codes}
    all_defs = {name: for_editors(sub) for name, sub in blocks.items()}
    all_defs |= {name: for_editors(sub) if name in block_defs else sub for name, sub in defs.items()}
    all_defs["node"] = by_type([
        {"type": "object", "$ref": "#/$defs/mapping"},
        {"type": "array", "items": node_ref},
        {"type": ["string", "number", "boolean", "null"]},
    ])
    all_defs["mapping"] = mapping(root=False)

    if fonts is None:
        from .fonts import schema_font_names

        fonts = schema_font_names()
    for name, sub in all_defs.items():
        if name.split(".")[0] in ("style", "tablestyle"):
            _suggest_fonts(sub, fonts)
    _suggest_fonts(front["_style"]["properties"]["fonts"], fonts)

    return {"$schema": DIALECT, "title": f"{app.name} document", **mapping(root=True), "$defs": all_defs}


def style_schema(defs: dict) -> dict:
    """
    `_style`: the document's text family (body, headings, code), its named
    `styles:` (each a partial family, used with `_textstyle: name`), and `fonts:`.
    """
    from .config.docstyles import FontSettings, StyleFamily

    family = _partial(_to_schema(StyleFamily, "style", defs))
    return {
        "type": "object",
        "description": "Text styles: body, headings and code, named styles, and fonts.",
        "properties": {
            **family.get("properties", {}),
            "styles": {
                "type": "object",
                "description": (
                    "Named text styles, used with `_textstyle: name`. Each sets only what "
                    "differs from the document's own body, headings and code."
                ),
                "additionalProperties": family,
            },
            "fonts": _partial(_to_schema(FontSettings, "fonts", defs)),
        },
    }


FONT_FIELDS = ("font", "fallback")


def _font_choice(field: dict, fonts: list[str]) -> dict:
    """A font field: one of 'fonts' suggested, any other name allowed."""
    out = {k: v for k, v in field.items() if k != "type"}
    out.setdefault("description", (
        "A font: a family (Ubuntu), a family and face (Ubuntu-Bold), or one face's full name. "
        "Run `ym fonts` to list them."
    ))
    out["anyOf"] = [{"enum": list(fonts)}, {"type": "string"}]
    return out


def _suggest_fonts(schema: dict, fonts: list[str]) -> None:
    """Gives the font fields of a style model's schema ('font', 'fallback', 'substitute') the font names."""
    props = schema.get("properties") or {}
    for key, field in list(props.items()):
        if key in FONT_FIELDS and field.get("type") == "string":
            props[key] = _font_choice(field, fonts)
        elif key == "substitute" and isinstance(field.get("additionalProperties"), dict):
            field["additionalProperties"] = _font_choice(field["additionalProperties"], fonts)


def _partial_path(partials: dict[str, "PartialInfo"]) -> dict:
    """A partial's name: one of the project's, suggested with what it is, or any other."""
    described = {"type": "string", "description": "The partial's `_data` name, or an absolute path."}
    if not partials:
        return described
    names = sorted(partials)
    # An editor reads the descriptions beside the enum they describe.
    offered = {"enum": names, "enumDescriptions": [_about(partials[n]) for n in names]}
    return {**described, "anyOf": [offered, {"type": "string"}]}


def _about(info: "PartialInfo") -> str:
    params = ", ".join(p.name for p in info.params)
    parts = [info.about or f"The partial {info.path.name}."]
    if params:
        parts.append(f"Parameters: {params}.")
    if info.needs:
        parts.append(f"Needs: {', '.join(u.name for u in info.needs)}.")
    return " ".join(parts)


def _with_for(name: str, info: "PartialInfo") -> dict:
    """When `path` is 'name', `with` suggests its parameters, then the names it needs."""
    properties: dict[str, Any] = {}
    for param in info.params:
        entry: dict[str, Any] = {"description": param.note or f"A parameter of {name}."}
        if param.default is not None:
            entry["default"] = param.default
            entry["description"] += f" Default: {json.dumps(param.default, ensure_ascii=False)}."
        properties[param.name] = entry
    for use in info.needs:
        properties.setdefault(use.name, {
            "description": f"{name} uses this (in {use.where}) without setting it: give it here, or set it in the document first.",
        })
    return {
        "if": {"properties": {"path": {"const": name}}, "required": ["path"]},
        "then": {"properties": {"with": {
            "type": "object",
            "description": _about(info),
            "properties": properties,
        }}},
    }


def project_partials(root: pathlib.Path) -> dict[str, "PartialInfo"]:
    """
    The partials a project's `_data` names, read. One that can't be read is left
    out: the schema is a help to editors, and the render reports the problem.
    """
    from .partials import catalog_for, describe, partials_in

    catalog = catalog_for(pathlib.Path(root))
    found = {}
    names = set(catalog.names())
    for name, path in partials_in(catalog).items():
        try:
            found[name] = describe(path, known=names)
        except Exception:  # noqa: BLE001
            continue
    return found


# --- the project's schema file, for editors ------------------------------------------------

MODELINE = "# yaml-language-server: $schema="


def schema_file(app: "Ymprint", project_root: pathlib.Path) -> pathlib.Path:
    """Where a project keeps the schema for 'app''s documents: `<app>.schema.json` at its root."""
    return pathlib.Path(project_root) / f"{app.name}.schema.json"


def write_schema_file(app: "Ymprint", path: pathlib.Path) -> bool:
    """
    Writes the schema for the documents of the project at 'path''s folder, if it
    differs from what is there: the app's blocks, the project's partials and fonts.
    True if written.
    """
    from .fonts import project_font_dirs, schema_font_names

    path = pathlib.Path(path)
    from .partial_blocks import project_blocks

    fonts = schema_font_names(project_font_dirs(app, path.parent))
    text = json.dumps(
        document_schema(app, partials=project_partials(path.parent), fonts=fonts, blocks=project_blocks(path.parent)),
        indent=2, ensure_ascii=False,
    ) + "\n"
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def has_modeline(text: str) -> bool:
    """Whether a document already names a schema for editors, in its first lines."""
    return any(line.startswith("# yaml-language-server:") for line in text.splitlines()[:5])


def modeline(document: pathlib.Path, schema: pathlib.Path) -> str:
    """The first line that points an editor at 'schema', from 'document'."""
    relative = pathlib.Path(os.path.relpath(schema, pathlib.Path(document).parent)).as_posix()
    return f"{MODELINE}{relative}\n"
