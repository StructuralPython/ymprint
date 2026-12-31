"""
What a partial takes and gives, found by reading it, without running it.

    from ymprint.partials import describe

    info = describe("library/beam_check.yml")
    info.params     # its `_vars`: name, default, and the comment that describes it
    info.needs      # names it uses but doesn't set: from `with`, or from the document
    info.creates    # names its code sets: what a `namespace` include puts under the name

`ym partial` prints the same, and a project's editor schema (`<app>.schema.json`)
uses it to suggest each partial's `with:` parameters.

A parameter is described by a comment on its `_vars` key, beside it or on the
lines above it, and the partial by the comment lines at the top of the file:

    # Bending check for a simply supported beam.
    _vars:
      span: 6.0        # m, the clear span
      # kN/m, factored
      w: 12.5

This reads the partial: it can't see what code does at run time
(`globals()[name] = ...`, `exec`, a star import). The render has the last word.
"""
from __future__ import annotations

import ast
import builtins
import dataclasses
import pathlib
import re
from typing import Any, Iterable, Optional

import jinja2
from jinja2 import meta

from .data_sources import YM_VAR, DataCatalog
from .errors import IncludeError
from .conditionals import CONDITIONAL_CODE, condition_names
from .includes import CONTENT_KEY, INCLUDE_CODE, PARTIAL_SUFFIXES
from .yaml_loader import load_yaml_text

CODE_BLOCKS = ("_py", "_hc")
_VAR_REF = re.compile(r"^\$([A-Za-z_]\w*)")
_BLOCK_KEY = re.compile(r"^(_[a-z][a-z0-9]*)(?:_.+)?$")
_ALWAYS_THERE = set(dir(builtins)) | {YM_VAR, "__name__", "__file__"}
CONFIG_SUFFIX = ".ymprint.yml"


@dataclasses.dataclass
class Param:
    """A parameter: a `_vars` key, its default and the comment that describes it."""

    name: str
    default: Any = None
    note: Optional[str] = None


@dataclasses.dataclass
class Use:
    """A name, and where in the partial it is first used or set (a block key, "text", "heading")."""

    name: str
    where: str


@dataclasses.dataclass
class PartialInfo:
    path: pathlib.Path
    # The comment lines at the top of the file.
    about: Optional[str] = None
    params: list[Param] = dataclasses.field(default_factory=list)
    # Names used before they are set that aren't parameters, `_data` names, the
    # document's data names or builtins: values the partial expects from `with`
    # or from the document.
    needs: list[Use] = dataclasses.field(default_factory=list)
    # Names its code sets at top level, in order (imports aside).
    creates: list[Use] = dataclasses.field(default_factory=list)
    # Its own `_data` names, the partials it includes, and its headings.
    data: list[str] = dataclasses.field(default_factory=list)
    includes: list[str] = dataclasses.field(default_factory=list)
    headings: list[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict:
        """Plain data, for JSON."""
        out = dataclasses.asdict(self)
        out["path"] = str(self.path)
        for param in out["params"]:
            param["default"] = plain(param["default"])
        return out

    def with_names(self) -> list[str]:
        """The names `with` may set usefully: the parameters, then what it needs."""
        return [p.name for p in self.params] + [u.name for u in self.needs]


def describe(path: str | pathlib.Path, known: Iterable[str] = ()) -> PartialInfo:
    """
    Reads the partial at 'path'. 'known' are names the including document
    provides (its data names, say), which are then not reported as needed.
    Raises IncludeError if it isn't a partial ymprint could include.
    """
    path = pathlib.Path(path).resolve()
    if path.suffix.lower() not in PARTIAL_SUFFIXES:
        raise IncludeError(f"A partial must be a .yml or .yaml file, got {path}.")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IncludeError(f"Can't read the partial {path}: {exc.strerror or exc}.") from None
    document = load_yaml_text(text, path)
    if not document:
        raise IncludeError(f"The partial {path.name} is empty.")
    if not isinstance(document, (dict, list)):
        raise IncludeError(f"The partial {path.name} must be a mapping or a list of content.")

    front = document if isinstance(document, dict) else {}
    local = _local_data(front.get("_data"), path.parent)
    defaults = front.get("_vars") or {}
    if not isinstance(defaults, dict):
        raise IncludeError(f"`_vars` in the partial {path.name} must be a mapping.")
    notes, about = _comments(text)
    info = PartialInfo(path=path, about=about, data=sorted(local))
    info.params = [Param(str(name), plain(value), notes.get(str(name))) for name, value in defaults.items()]

    scan = _Scan({*known, *local, *(str(k) for k in defaults)})
    content: Any = document
    if isinstance(document, dict):
        content = {k: v for k, v in document.items() if k not in ("_vars", "_data", "_choices", "_choices_labels")}
        if list(content) == [CONTENT_KEY]:
            content = content[CONTENT_KEY]
    _walk(content, scan, path.parent, local, info)
    info.needs = [Use(n, w) for n, w in scan.needs.items()]
    info.creates = [Use(n, w) for n, w in scan.creates.items()]
    return info


def _is_block(item) -> bool:
    """A block of content: a paragraph, or a mapping of one key (a `_code` block, or a heading over its content)."""
    return isinstance(item, str) or (isinstance(item, dict) and len(item) == 1)


def _is_blocks(value) -> bool:
    return isinstance(value, list) and bool(value) and all(_is_block(i) for i in value)


def looks_like_document(document) -> bool:
    """
    Whether parsed YAML is shaped like content (a partial or document) rather than
    data: a list of blocks, a mapping with front matter (keys starting with "_",
    such as `_vars` and `_content`), or headings over lists of blocks (a heading
    may also hold a paragraph). Records, and lists beside other values, are data.
    """
    if isinstance(document, list):
        return _is_blocks(document)
    if not isinstance(document, dict) or not document:
        return False
    if any(str(k).startswith("_") for k in document):
        return True
    values = list(document.values())
    return all(isinstance(v, str) or _is_blocks(v) for v in values) and any(_is_blocks(v) for v in values)


def looks_like_partial(path: pathlib.Path) -> bool:
    """
    Whether a `_data` file is a partial rather than data: a .yml file (not a
    project config) shaped like content (looks_like_document).
    """
    path = pathlib.Path(path)
    if path.suffix.lower() not in PARTIAL_SUFFIXES or path.name.endswith(CONFIG_SUFFIX) or not path.is_file():
        return False
    try:
        document = load_yaml_text(path.read_text(encoding="utf-8"), path)
    except Exception:  # noqa: BLE001 - not readable, so not offered
        return False
    return looks_like_document(document)


def partials_in(catalog: DataCatalog) -> dict[str, pathlib.Path]:
    """The `_data` names in 'catalog' that are partials, with their files, by name."""
    found = {}
    for name in sorted(catalog.names()):
        source = catalog.sources[name]
        if source.producers or source.path is None:
            continue
        if looks_like_partial(source.path):
            found[name] = source.path
    return found


def catalog_for(start: pathlib.Path, document: Optional[pathlib.Path] = None) -> DataCatalog:
    """
    The data names a document at 'document' (or any document in the project at
    'start') sees: its project's `_data`, then its own. Empty outside a project.
    """
    from .config.config_loaders import locate_config_file

    start = pathlib.Path(start).resolve()
    config = locate_config_file(start if start.is_dir() else start.parent)
    root = config.parent if config else start if start.is_dir() else start.parent
    document_data = None
    if document is not None:
        try:
            own = load_yaml_text(pathlib.Path(document).read_text(encoding="utf-8"), document)
            document_data = own.get("_data") if isinstance(own, dict) else None
        except Exception:  # noqa: BLE001 - a half-written document still sees its project's names
            document_data = None
    base = pathlib.Path(document).resolve().parent if document is not None else root
    return DataCatalog.from_config([config] if config else [], document_data, base, document, root)


def plain(value: Any) -> Any:
    """'value' as plain JSON-able data (ruamel's types become dict, list, str...)."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return str(value)


# --- reading ------------------------------------------------------------------------------


def _local_data(declarations: Any, base: pathlib.Path) -> dict[str, Optional[pathlib.Path]]:
    found: dict[str, Optional[pathlib.Path]] = {}
    if not isinstance(declarations, dict):
        return found
    for name, entry in declarations.items():
        target = entry.get("path") if isinstance(entry, dict) else entry
        found[str(name)] = (base / str(target)).resolve() if isinstance(target, str) and target else None
    return found


class _Scan:
    def __init__(self, known: set[str]):
        self.defined = set(known)
        self.needs: dict[str, str] = {}
        self.creates: dict[str, str] = {}

    def use(self, name: str, where: str) -> None:
        if name not in self.defined and name not in _ALWAYS_THERE and name not in self.needs:
            self.needs[name] = where

    def set(self, name: str, where: str) -> None:
        if name.startswith("_"):
            return
        self.defined.add(name)
        self.creates.setdefault(name, where)


class _PyNames(ast.NodeVisitor):
    """Top-level names a piece of Python reads before it sets them, and the names it sets."""

    def __init__(self, scan: _Scan, where: str):
        self.scan, self.where = scan, where
        self.local: list[set[str]] = []

    def _bind(self, name: str) -> None:
        if self.local:
            self.local[-1].add(name)
        else:
            self.scan.set(name, self.where)

    def _known(self, name: str) -> None:
        # An import: a name the code can use, but not a result worth listing.
        if self.local:
            self.local[-1].add(name)
        else:
            self.scan.defined.add(name)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if not any(node.id in scope for scope in self.local):
                self.scan.use(node.id, self.where)
        else:
            self._bind(node.id)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)  # the right side is read first
        for target in node.targets:
            self.visit(target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            if not self.local:
                self.scan.use(node.target.id, self.where)
            self._bind(node.target.id)
        else:
            self.visit(node.target)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value:
            self.visit(node.value)
        self.visit(node.target)

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self.visit(node.target)
        for statement in node.body + node.orelse:
            self.visit(statement)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._known((alias.asname or alias.name).split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                self._known(alias.asname or alias.name)

    def _function(self, node, name: Optional[str]) -> None:
        if name:
            self._bind(name)
        for decorator in getattr(node, "decorator_list", []):
            self.visit(decorator)
        args = node.args
        for default in args.defaults + [d for d in args.kw_defaults if d]:
            self.visit(default)
        params = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
        params |= {a.arg for a in (args.vararg, args.kwarg) if a}
        body = node.body if isinstance(node.body, list) else [node.body]
        assigned = {
            n.id for statement in body for n in ast.walk(statement)
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)
        }
        self.local.append(params | assigned)
        for statement in body:
            self.visit(statement)
        self.local.pop()

    def visit_FunctionDef(self, node) -> None:
        self._function(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node) -> None:
        self._function(node, None)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for base in node.bases:
            self.visit(base)
        self._bind(node.name)

    def _comprehension(self, node, results) -> None:
        self.local.append(set())
        for generator in node.generators:
            self.visit(generator.iter)
            for n in ast.walk(generator.target):
                if isinstance(n, ast.Name):
                    self.local[-1].add(n.id)
            for condition in generator.ifs:
                self.visit(condition)
        for result in results:
            self.visit(result)
        self.local.pop()

    def visit_ListComp(self, node) -> None:
        self._comprehension(node, [node.elt])

    visit_SetComp = visit_GeneratorExp = visit_ListComp

    def visit_DictComp(self, node) -> None:
        self._comprehension(node, [node.key, node.value])


def _scan_python(source: str, scan: _Scan, where: str) -> None:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise IncludeError(f"{where}: Python syntax error on line {exc.lineno}: {exc.msg}") from None
    _PyNames(scan, where).visit(tree)


def _scan_text(text: str, scan: _Scan, where: str) -> None:
    match = _VAR_REF.match(text.strip())
    if match:
        scan.use(match.group(1), where)
    if "{{" in text or "{%" in text:
        try:
            # A `{% set %}` lasts only to the end of its own text, so it isn't a result.
            for name in sorted(meta.find_undeclared_variables(jinja2.Environment().parse(text))):
                scan.use(name, where)
        except jinja2.TemplateSyntaxError:
            for name in re.findall(r"\{\{\s*([A-Za-z_]\w*)", text):
                scan.use(name, where)


def _walk(node: Any, scan: _Scan, base: pathlib.Path, data: dict, info: PartialInfo, where: str = "text", in_block: bool = False) -> None:
    """Scans 'node' for names; 'in_block' when it's (part of) a block's value, whose keys are its fields."""
    if isinstance(node, str):
        _scan_text(node, scan, where)
    elif isinstance(node, list):
        for item in node:
            _walk(item, scan, base, data, info, where, in_block)
    elif isinstance(node, dict) and in_block:
        for value in node.values():  # a block's fields (caption, echo...): not headings
            _walk(value, scan, base, data, info, where, True)
    elif isinstance(node, dict):
        for key, value in node.items():
            key = str(key)
            match = _BLOCK_KEY.match(key)
            code = match.group(1) if match else None
            if code in CODE_BLOCKS:
                _code_block(key, value, scan, base, data, info)
            elif code == INCLUDE_CODE:
                target = value if isinstance(value, str) else value.get("path") if isinstance(value, dict) else None
                if target:
                    info.includes.append(str(target))
                if isinstance(value, dict):
                    parameters = value.get("with")
                    for given in (parameters.values() if isinstance(parameters, dict) else ()):
                        _walk(given, scan, base, data, info, key, True)  # its keys are names, not headings
                    if value.get("vars") is not None:
                        _walk(value["vars"], scan, base, data, info, key, True)
                    if value.get("namespace"):
                        scan.set(str(value["namespace"]), key)
            elif code == CONDITIONAL_CODE and isinstance(value, dict):
                for name in condition_names(value.get("condition")):
                    scan.use(name, key)
                for branch in ("content", "else"):  # document content, as under a heading
                    _walk(value.get(branch), scan, base, data, info, where)
            elif code:
                _walk(value, scan, base, data, info, key, True)
            else:
                info.headings.append(key)
                _scan_text(key, scan, "heading")
                _walk(value, scan, base, data, info, where)


def _code_block(key: str, value: Any, scan: _Scan, base: pathlib.Path, data: dict, info: PartialInfo) -> None:
    source = value if isinstance(value, str) else value.get("source") if isinstance(value, dict) else None
    target = value.get("path") if isinstance(value, dict) else None
    where = key
    if target:
        file = data.get(str(target)) or base / str(target)
        try:
            source = pathlib.Path(file).read_text(encoding="utf-8")
            where = f"{key} ({pathlib.Path(file).name})"
        except OSError:
            source = None
    if isinstance(source, str):
        _scan_python(source, scan, where)
    if isinstance(value, dict):
        rest = {k: v for k, v in value.items() if k not in ("source", "path")}
        _walk(rest, scan, base, data, info, key, True)


def _comments(text: str) -> tuple[dict[str, str], Optional[str]]:
    """The comments on `_vars` keys (beside them, or on the lines above), and the file's opening comment."""
    lines = text.splitlines()
    about = []
    for line in lines:
        if line.startswith("#"):
            if line.startswith("# yaml-language-server:"):
                continue
            about.append(line.lstrip("#").strip())
        elif line.strip():
            break
    notes: dict[str, str] = {}
    inside, pending, indent = False, [], None
    for line in lines:
        if re.match(r"^_vars\s*:", line):
            inside, pending = True, []
            continue
        if not inside:
            continue
        if line.strip() and not line.startswith((" ", "\t", "#")):
            break
        stripped = line.strip()
        if stripped.startswith("#"):
            pending.append(stripped.lstrip("#").strip())
            continue
        match = re.match(r"^(\s+)([A-Za-z_]\w*)\s*:(.*)$", line)
        if not match:
            continue
        if indent is None:
            indent = len(match.group(1))
        if len(match.group(1)) != indent:
            continue
        beside = re.search(r"\s#\s?(.*)$", match.group(3))
        note = " ".join([*pending, beside.group(1).strip()] if beside else pending).strip()
        if note:
            notes[match.group(2)] = note
        pending = []
    return notes, " ".join(a for a in about if a).strip() or None
