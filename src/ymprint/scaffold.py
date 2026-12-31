"""
Project scaffolding, the logic behind `ymproj`: create a project config, add
documents, scripts and data files to it, take them out again, and find the
documents an author can edit.

Nothing here prompts or prints; `ymprint.cli.project` does that. Apps can call
these functions from Python::

    from ymprint import Ymprint
    from ymprint.scaffold import add_file, init_project

    app = Ymprint()
    config = init_project(pathlib.Path("bridge"))
    add_file(app, config, pathlib.Path("bridge/6-documentation/report.yml"))
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import shutil
import string
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.tokens import CommentToken

from .config_hooks import with_add_hooks
from .config.config_loaders import locate_config_file
from .exports import write_text_atomic
from .data_sources import DEFAULT_BUILD_DIR, YM_VAR, DataSourceError, loader_for, resolve_build_dir
from .project import Project

if TYPE_CHECKING:
    from .app import Ymprint

PROJECT_SUFFIX = ".ymprint.yml"
DOCUMENT_SUFFIXES = {".yml", ".yaml"}
SCRIPT_SUFFIXES = {".py"}
# Folders `edit` never looks in, besides the build folder.
SKIPPED_FOLDERS = {"__pycache__", "node_modules"}

FileKind = Literal["document", "script", "data"]
Role = Optional[Literal["data", "from", "partial"]]

PROJECT_HEADER = """\
# The ymprint project config for {name}.
#
# _data declares the project's data sources by name; _build.documents lists the
# documents `ym build` renders. `add` fills both in as you add files.
"""
EMPTY_PROJECT = """\
_data:
_build:
  documents: []
"""
PROJECT_TEMPLATE = PROJECT_HEADER + EMPTY_PROJECT


class ScaffoldError(Exception):
    """A request ymproj cannot carry out; the message says why."""


class ExistingProjectError(ScaffoldError):
    """
    A project can't go here: there is a project config at or above the folder,
    or one below it that the new project would contain. A project holds one
    project config, as a git repository holds one `.git`.
    """

    def __init__(self, config: pathlib.Path, *, inside: bool = False, more: int = 0):
        self.config = config
        self.inside = inside
        if inside:
            others = f" (and {more} more)" if more else ""
            super().__init__(
                f"There is already a project inside this folder: {config}{others}. "
                "A project can't contain another one: start this one elsewhere, or move that project out first."
            )
        else:
            super().__init__(f"This folder is already in a project: {config}. A project can't contain another one.")


# --- where a project can go ---------------------------------------------------------


def nearest_existing(path: pathlib.Path) -> pathlib.Path:
    """'path', or its nearest ancestor that exists."""
    path = pathlib.Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path.resolve()


def git_root(start: pathlib.Path) -> Optional[pathlib.Path]:
    """The nearest folder at or above 'start' with a .git in it."""
    for folder in [start, *start.parents]:
        if (folder / ".git").exists():
            return folder
    return None


@dataclass
class FolderChoice:
    """The folders a project config can go in, nearest first, and the default."""

    folders: list[pathlib.Path]
    default: int
    git_root: Optional[pathlib.Path]

    def label(self, folder: pathlib.Path) -> str:
        notes = []
        if folder == self.folders[0]:
            notes.append("here")
        if folder == self.git_root:
            notes.append("git root")
        if folder == pathlib.Path.home().resolve():
            notes.append("home")
        return f"{folder}" + (f"  ({', '.join(notes)})" if notes else "")


def folder_choice(start: pathlib.Path) -> FolderChoice:
    """
    The folders from 'start' up to the git root or the home folder, whichever
    comes first (or the filesystem root). The git root is the default; with no
    git root, 'start'.
    """
    start = nearest_existing(start)
    root = git_root(start)
    home = pathlib.Path.home().resolve()
    folders = []
    for folder in [start, *start.parents]:
        # Never offer the filesystem root or a folder directly in it (/, /tmp, C:\\Users).
        if folders and len(folder.parts) <= 2:
            break
        folders.append(folder)
        if folder == root or folder == home:
            break
    default = folders.index(root) if root in folders else 0
    return FolderChoice(folders, default, root)


def absolute(path: pathlib.Path) -> pathlib.Path:
    """'path' made absolute, with `.` and `..` folded away (without resolving links)."""
    path = pathlib.Path(path).expanduser().absolute()
    parts: list[str] = []
    for part in path.parts[1:]:
        if part == "..":
            if parts:
                parts.pop()
        elif part != ".":
            parts.append(part)
    return pathlib.Path(path.anchor, *parts)


def is_home(folder: pathlib.Path) -> bool:
    try:
        return absolute(folder).resolve() == pathlib.Path.home().resolve()
    except OSError:
        return False


def other_configs(config: pathlib.Path) -> list[pathlib.Path]:
    """The other project configs in the same folder as 'config' (only the first is ever used)."""
    return sorted(p for p in config.parent.glob("*" + PROJECT_SUFFIX) if p.resolve() != config.resolve())


def project_config_name(folder: pathlib.Path, name: Optional[str] = None) -> str:
    """The project config's file name: <name or folder name>.ymprint.yml."""
    name = name or folder.name or "project"
    return name if name.endswith(PROJECT_SUFFIX) else name + PROJECT_SUFFIX


def find_project_config(start: pathlib.Path) -> Optional[pathlib.Path]:
    """The nearest project config at or above 'start' (which need not exist yet)."""
    return locate_config_file(nearest_existing(start))


def project_configs_below(folder: pathlib.Path) -> list[pathlib.Path]:
    """
    The project configs in the folders under 'folder' (not in it), skipping the
    folders a project never holds documents in (hidden ones, virtual
    environments, `build/`, …). Empty if 'folder' doesn't exist.
    """
    folder = pathlib.Path(folder)
    if not folder.is_dir():
        return []
    found: list[pathlib.Path] = []
    for here, subfolders, names in os.walk(folder):
        here_path = pathlib.Path(here)
        subfolders[:] = sorted(
            s for s in subfolders
            if not _skipped_folder(here_path / s, folder, folder / "build") and not (here_path / s / "pyvenv.cfg").is_file()
        )
        if here_path != folder:
            found.extend(here_path / n for n in sorted(names) if n.endswith(PROJECT_SUFFIX))
    return found


def init_project(
    folder: pathlib.Path,
    name: Optional[str] = None,
    *,
    template: Optional[pathlib.Path] = None,
) -> pathlib.Path:
    """
    Writes a new project config in 'folder' (created if need be) and returns it.
    Raises ExistingProjectError when the folder is already in a project, or a
    folder under it holds a project config: a project holds one project config.
    With 'template', the project starts from that project template (see
    start_project).
    """
    return start_project(folder, name, template=template).config


@dataclass
class InitResult:
    config: pathlib.Path
    # Files copied in from the project template, relative to the project, and ones that were kept as they were.
    copied: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


TEMPLATE_CONFIG = "config.yml"
# Never copied from a project template.
TEMPLATE_SKIPPED = {"__pycache__", ".DS_Store"}


def init_values(folder: pathlib.Path) -> dict[str, str]:
    """The `{{ init.* }}` values for a project started in 'folder'."""
    words = folder.name.replace("-", " ").replace("_", " ").split()
    return {
        "project": " ".join(w[:1].upper() + w[1:] for w in words) or folder.name,
        "folder": folder.name,
        "date": datetime.date.today().isoformat(),
        "author": author_name(),
    }


def start_project(
    folder: pathlib.Path,
    name: Optional[str] = None,
    *,
    template: Optional[pathlib.Path] = None,
) -> InitResult:
    """
    Writes a new project config in 'folder', as init_project does, and returns
    what was written.

    A project template is a folder that a new project starts from. Its
    `config.yml` holds project config settings (house style, `_add` rules,
    `_data` entries) and becomes the start of the project config; every other
    file in it is copied into the project at the same relative path, an
    existing file never being replaced. `{{ init.project }}`,
    `{{ init.folder }}`, `{{ init.date }}` and `{{ init.author }}` in
    `config.yml` and the copied text files are filled in. The project keeps
    no link to the template.

    A project holds one project config: ExistingProjectError if 'folder' is
    already in a project, or a folder under it holds a project config.
    """
    folder = absolute(folder)
    existing = find_project_config(folder)
    if existing is not None:
        raise ExistingProjectError(existing)
    below = project_configs_below(folder)
    if below:
        raise ExistingProjectError(below[0], inside=True, more=len(below) - 1)
    path = folder / project_config_name(folder, name)
    header = PROJECT_HEADER.format(name=folder.name or str(folder))
    files: list[tuple[pathlib.Path, pathlib.Path]] = []
    if template is None:
        text = header + EMPTY_PROJECT
    else:
        template = absolute(pathlib.Path(template))
        values = init_values(folder)
        text = header + template_config_text(template, values)
        files = [(source, folder / source.relative_to(template)) for source in template_files(template)]
    folder.mkdir(parents=True, exist_ok=True)
    result = InitResult(config=path)
    for source, target in files:
        relative = target.relative_to(folder).as_posix()
        if target.exists():
            result.kept.append(relative)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_template_file(source, target, values)
        result.copied.append(relative)
    write_text_atomic(path, text)
    result.config = path.resolve()
    result.copied.sort()
    result.kept.sort()
    return result


def template_files(template: pathlib.Path) -> list[pathlib.Path]:
    """The files a project template copies into a new project: all but config.yml."""
    found = []
    for here, subfolders, names in template.walk():
        subfolders[:] = sorted(s for s in subfolders if s not in TEMPLATE_SKIPPED)
        for name in sorted(names):
            source = here / name
            if name in TEMPLATE_SKIPPED or source == template / TEMPLATE_CONFIG:
                continue
            found.append(source)
    return found


def template_config_text(template: pathlib.Path, values: dict[str, str]) -> str:
    """The settings in 'template''s config.yml, filled in, with `_data` and `_build` added if missing."""
    if not template.is_dir():
        raise ScaffoldError(f"The project template {template} is not a folder.")
    config = template / TEMPLATE_CONFIG
    if not config.is_file():
        raise ScaffoldError(
            f"The project template {template} has no {TEMPLATE_CONFIG}: it holds the settings a new project config starts with."
        )
    text = fill_placeholders(config.read_text(encoding="utf-8"), "init", values, str(config))
    try:
        data = YAML(typ="safe", pure=True).load(text)
    except YAMLError as exc:
        raise ScaffoldError(f"{config} is not valid YAML: {str(exc).splitlines()[0]}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ScaffoldError(f"{config} must be a mapping of project config settings.")
    if text and not text.endswith("\n"):
        text += "\n"
    if "_data" not in data:
        text += "_data:\n"
    if "_build" not in data:
        text += "_build:\n  documents: []\n"
    return text


def copy_template_file(source: pathlib.Path, target: pathlib.Path, values: dict[str, str]) -> None:
    """Copies one project template file, filling in `{{ init.* }}` in a text file that uses them."""
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None and _placeholder("init").search(text):
        write_text_atomic(target, fill_placeholders(text, "init", values, str(source)))
    else:
        shutil.copy2(source, target)


def _placeholder(namespace: str) -> re.Pattern:
    return re.compile(r"\{\{\s*" + namespace + r"\.([A-Za-z_]\w*)\s*\}\}")


def fill_placeholders(text: str, namespace: str, values: dict[str, Any], where: str) -> str:
    """
    'text' with each `{{ namespace.name }}` replaced by values[name]. Other
    `{{ }}` (the document's own Jinja) are left alone.
    """
    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            raise ScaffoldError(
                f"{where} uses {{{{ {namespace}.{key} }}}}, which isn't filled in here. "
                f"The ones that are: {', '.join(f'{namespace}.{k}' for k in values)}."
            )
        value = values[key]
        return "" if value is None else str(value)

    return _placeholder(namespace).sub(replace, text)


def author_name() -> str:
    """Who is adding the file: $YMPRINT_AUTHOR, else git's user.name, else ""."""
    name = os.environ.get("YMPRINT_AUTHOR")
    if name:
        return name
    try:
        found = subprocess.run(
            ["git", "config", "user.name"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return found.stdout.strip()


def gitignore_needed(project_root: pathlib.Path) -> Optional[pathlib.Path]:
    """
    The .gitignore to add the build folder to, when the project is in a git
    repository and no .gitignore between the project and the git root ignores
    it already; else None.
    """
    root = git_root(project_root)
    if root is None:
        return None
    wanted = {DEFAULT_BUILD_DIR, f"{DEFAULT_BUILD_DIR}/"}
    for folder in [project_root, *project_root.parents]:
        ignore = folder / ".gitignore"
        if ignore.is_file():
            here = (project_root / DEFAULT_BUILD_DIR).relative_to(folder).as_posix()
            accepted = wanted | {f"/{here}", f"/{here}/", here, f"{here}/"}
            lines = {line.strip() for line in ignore.read_text(encoding="utf-8").splitlines()}
            if lines & accepted:
                return None
        if folder == root:
            break
    return project_root / ".gitignore"


def add_to_gitignore(gitignore: pathlib.Path) -> None:
    """Appends the build folder to 'gitignore', creating it if need be."""
    text = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    gitignore.write_text(text + f"{DEFAULT_BUILD_DIR}/\n", encoding="utf-8")


# --- editing the project config ----------------------------------------------------


_KEY_LINE = re.compile(r"^(?P<indent> *)(?P<key>[^#\s-][^:]*):")
_ITEM_LINE = re.compile(r"^(?P<indent> *)- ")


def guess_indent(text: str) -> tuple[int, int, int]:
    """
    (mapping, sequence, offset) indents for ruamel, from the file's own nested
    blocks: the first indented key, and the first block sequence item. Defaults
    to 2/4/2 (`- ` indented two under its key).
    """
    mapping = sequence = offset = None
    lines = text.splitlines()
    # Prefer the blocks ymproj edits, when the file has them.
    edited, inside = [], False
    for line in lines:
        if line and not line[0].isspace() and not line.startswith("#"):
            inside = line.split(":", 1)[0].strip() in {"_data", "_build"}
        if inside:
            edited.append(line)
    if any(line[:1] == " " for line in edited):
        lines = edited
    for i, line in enumerate(lines):
        key = _KEY_LINE.match(line)
        if key and mapping is None and key["indent"]:
            mapping = len(key["indent"])
        item = _ITEM_LINE.match(line)
        if item and offset is None:
            # The key this item belongs to: the nearest line above with less indent.
            for above in reversed(lines[:i]):
                parent = _KEY_LINE.match(above)
                if parent and len(parent["indent"]) <= len(item["indent"]):
                    offset = len(item["indent"]) - len(parent["indent"])
                    break
    mapping = mapping or 2
    offset = 2 if offset is None else offset
    sequence = offset + 2
    return mapping, sequence, offset


def _detach_trailing(container: Any, key: Any) -> Optional[CommentToken]:
    """
    Takes the comment lines that follow the last entry of 'container' (whose
    last key or index is 'key'), which really sit above whatever comes next,
    and returns them. A comment on the entry's own line stays.
    """
    value = container[key]
    if isinstance(value, CommentedMap) and len(value):
        return _detach_trailing(value, list(value)[-1])
    if isinstance(value, CommentedSeq) and len(value):
        return _detach_trailing(value, len(value) - 1)
    position = 0 if isinstance(container, CommentedSeq) else 2
    entry = container.ca.items.get(key)
    token = entry[position] if entry else None
    if token is None:
        return None
    text = token.value
    end = text.find("\n")
    if end < 0 or not text[end + 1:].strip():
        return None
    own, following = text[:end + 1], text[end + 1:]
    entry[position] = CommentToken(own, token.start_mark, None) if own.strip() else None
    return CommentToken("\n" + following, token.start_mark, None)


def _attach_trailing(container: Any, key: Any, token: Optional[CommentToken]) -> None:
    """Puts 'token' after the entry 'key' of 'container' (after its last nested entry)."""
    if token is None:
        return
    value = container[key]
    if isinstance(value, CommentedMap) and len(value):
        return _attach_trailing(value, list(value)[-1], token)
    if isinstance(value, CommentedSeq) and len(value):
        return _attach_trailing(value, len(value) - 1, token)
    position = 0 if isinstance(container, CommentedSeq) else 2
    container.ca.items.setdefault(key, [None, None, None, None])[position] = token


def append_item(seq: CommentedSeq, value: Any) -> None:
    """Appends to 'seq', keeping a comment that followed its last item after the new one."""
    token = _detach_trailing(seq, len(seq) - 1) if len(seq) else None
    seq.append(value)
    _attach_trailing(seq, len(seq) - 1, token)


def add_entry(mapping: CommentedMap, key: str, value: Any) -> None:
    """Adds 'key' at the end of 'mapping', keeping a comment that followed its last entry after the new one."""
    token = _detach_trailing(mapping, list(mapping)[-1]) if len(mapping) else None
    mapping[key] = value
    _attach_trailing(mapping, key, token)


def delete_entry(container: Any, key: Any) -> None:
    """Deletes an entry; a comment that followed it, when it was the last, moves to the new last entry."""
    last = (len(container) - 1) if isinstance(container, CommentedSeq) else (list(container)[-1] if len(container) else None)
    token = _detach_trailing(container, key) if key == last else None
    del container[key]
    if token is not None and len(container):
        new_last = len(container) - 1 if isinstance(container, CommentedSeq) else list(container)[-1]
        _attach_trailing(container, new_last, token)


class ProjectConfig:
    """
    A project config opened for editing. ruamel.yaml round-trips it, so
    comments, key order and quotes are kept; save() writes it atomically.
    """

    def __init__(self, path: pathlib.Path):
        self.path = pathlib.Path(path).resolve()
        self.root = self.path.parent
        self.text = self.path.read_text(encoding="utf-8")
        self.yaml = YAML()
        self.yaml.preserve_quotes = True
        mapping, sequence, offset = guess_indent(self.text)
        self.yaml.indent(mapping=mapping, sequence=sequence, offset=offset)
        self.yaml.width = 4096
        try:
            data = self.yaml.load(self.text)
        except YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
            problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
            raise ScaffoldError(f"{self.path} is not valid YAML{where}: {problem}. Fix it, then try again.") from None
        if data is None:
            data = CommentedMap()
        if not isinstance(data, CommentedMap):
            raise ScaffoldError(f"{self.path.name} must be a mapping of settings.")
        self.data = data
        # Notes for the user: parts of the file whose layout may change.
        self.notes: list[str] = []
        self.changed = False

    # paths

    def relative(self, path: pathlib.Path) -> str:
        """'path' relative to the config's folder, with / separators."""
        path = absolute(path)
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            try:
                return path.resolve().relative_to(self.root).as_posix()
            except ValueError:
                raise ScaffoldError(f"{path} is outside the project in {self.root}.") from None

    def resolve(self, relative: str) -> pathlib.Path:
        return (self.root / str(relative)).resolve()

    # sections

    def _note_layout(self, node: Any, where: str) -> None:
        flow = getattr(getattr(node, "fa", None), "flow_style", lambda: False)()
        anchored = getattr(getattr(node, "anchor", None), "value", None)
        if (flow and len(node)) or anchored:
            note = f"{where} in {self.path.name} uses {'flow style' if flow else 'an anchor'}; its layout may change."
            if note not in self.notes:
                self.notes.append(note)

    def _writing(self, node: Any, where: str) -> Any:
        """'node' is about to be changed: note an unusual layout, and make an empty one block style."""
        self._note_layout(node, where)
        return self._block(node)

    def _block(self, node: Any) -> Any:
        """An empty flow-style collection becomes block style before anything is added."""
        if isinstance(node, (CommentedMap, CommentedSeq)) and not len(node):
            node.fa.set_block_style()
        return node

    def data_section(self, create: bool = True) -> Optional[CommentedMap]:
        section = self.data.get("_data")
        if section is None:
            if not create:
                return None
            section = CommentedMap()
            self.data["_data"] = section
        if not isinstance(section, CommentedMap):
            raise ScaffoldError(f"`_data` in {self.path.name} must be a mapping of names to data sources.")
        return section

    def blocks_section(self, create: bool = True) -> Optional[CommentedMap]:
        section = self.data.get("_blocks")
        if section is None:
            if not create:
                return None
            section = CommentedMap()
            self.data["_blocks"] = section
        if not isinstance(section, CommentedMap):
            raise ScaffoldError(f"`_blocks` in {self.path.name} must map block codes to partials' `_data` names.")
        return section

    def drop_blocks_of(self, names: set[str]) -> list[str]:
        """Takes out the `_blocks` entries made from the `_data` 'names'. Returns what changed."""
        section = self.blocks_section(create=False)
        changes = []
        for code in list(section or {}):
            if str(section[code]) in names:
                delete_entry(self._writing(section, "`_blocks`"), code)
                changes.append(f"removed the block {code}, made from that partial")
        if changes:
            self.changed = True
        return changes

    def build_documents(self, create: bool = True) -> Optional[CommentedSeq]:
        build = self.data.get("_build")
        if build is None:
            if not create:
                return None
            build = CommentedMap()
            self.data["_build"] = build
        if not isinstance(build, CommentedMap):
            raise ScaffoldError(f"`_build` in {self.path.name} must be a mapping.")
        documents = build.get("documents")
        if documents is None or isinstance(documents, str):
            if documents is None and not create:
                return None
            if isinstance(documents, str) and not create:
                return CommentedSeq([documents])
            documents = CommentedSeq([documents] if isinstance(documents, str) else [])
            build["documents"] = documents
        if not isinstance(documents, CommentedSeq):
            raise ScaffoldError(f"`_build.documents` in {self.path.name} must be a list of paths or globs.")
        return documents

    def render_entries(self) -> Optional[CommentedMap]:
        section = self.data.get("_render")
        return section if isinstance(section, CommentedMap) else None

    # questions

    def pattern_matching(self, relative: str) -> Optional[str]:
        """The `_build.documents` entry that already builds 'relative', if any."""
        documents = self.build_documents(create=False) or []
        target = pathlib.PurePosixPath(relative)
        for pattern in documents:
            normal = pathlib.PurePosixPath(str(pattern).removeprefix("./"))
            if normal == target or target.full_match(normal):
                return str(pattern)
        return None

    def producers(self, entry: Any) -> list[str]:
        if not isinstance(entry, dict):
            return []
        found = entry.get("from") or []
        return [found] if isinstance(found, str) else [str(p) for p in found]

    def built_elsewhere(self, relative: str) -> Optional[str]:
        """How 'relative' is already in the build other than by `_build.documents`."""
        target = self.resolve(relative)
        for name, entry in (self.data_section(create=False) or {}).items():
            if any(self.resolve(p) == target for p in self.producers(entry)):
                return f"`from:` of `_data` entry {name!r}"
        for document in self.render_entries() or {}:
            if self.resolve(document) == target:
                return "its `_render` entry"
        return None

    # changes

    def register_data(self, name: str, relative: str) -> None:
        section = self.data_section()
        if name in section:
            raise ScaffoldError(f"`_data` already declares {name!r} in {self.path.name}.")
        add_entry(self._writing(section, "`_data`"), name, relative)
        self.changed = True

    def register_producer(self, name: str, relative: str) -> None:
        section = self.data_section()
        if name not in section:
            entry = CommentedMap()
            entry["from"] = relative
            add_entry(self._writing(section, "`_data`"), name, entry)
            self.changed = True
            return
        entry = section[name]
        if not isinstance(entry, dict) or not entry.get("from"):
            raise ScaffoldError(
                f"`_data` entry {name!r} in {self.path.name} is read from a file, not produced; "
                "a new file cannot produce it too."
            )
        if entry.get("path"):
            raise ScaffoldError(
                f"`_data` entry {name!r} in {self.path.name} has a `path`, so it can have only one producer."
            )
        producers = self.producers(entry)
        if relative in producers:
            return
        if isinstance(entry["from"], str):
            token = _detach_trailing(entry, "from")
            entry["from"] = CommentedSeq([entry["from"]])
            _attach_trailing(entry, "from", token)
        append_item(self._writing(entry["from"], f"`from:` of {name!r}"), relative)
        self.changed = True

    def register_document(self, relative: str) -> Optional[str]:
        """Adds 'relative' to `_build.documents`; returns what already builds it instead, if anything."""
        already = self.pattern_matching(relative)
        if already is not None:
            return f"`_build.documents` entry `{already}`"
        elsewhere = self.built_elsewhere(relative)
        if elsewhere is not None:
            return elsewhere
        append_item(self._writing(self.build_documents(), "`_build.documents`"), relative)
        self.changed = True
        return None

    def unregister(self, relative: str) -> tuple[list[str], Optional[str]]:
        """
        Takes 'relative' out of `_build.documents` (an exact entry), `_data`
        and `from:` lists and `_render`. Returns what changed, and the glob that
        still builds it, if one does.
        """
        changes: list[str] = []
        target = self.resolve(relative)
        documents = self.build_documents(create=False)
        if documents is not None:
            for i in reversed(range(len(documents))):
                entry = str(documents[i])
                if not any(c in entry for c in "*?[") and self.resolve(entry) == target:
                    delete_entry(self._writing(documents, "`_build.documents`"), i)
                    changes.append(f"removed `{entry}` from `_build.documents`")
        still = self.pattern_matching(relative)
        section = self.data_section(create=False)
        for name in list(section or {}):
            entry = section[name]
            path = entry if isinstance(entry, str) else entry.get("path") if isinstance(entry, dict) else None
            producers = self.producers(entry)
            if path is not None and not producers and self.resolve(path) == target:
                delete_entry(self._writing(section, "`_data`"), name)
                changes.append(f"removed `_data` entry {name!r}")
                changes.extend(self.drop_blocks_of({str(name)}))
                continue
            keep = [p for p in producers if self.resolve(p) != target]
            if len(keep) == len(producers):
                continue
            if not keep:
                delete_entry(self._writing(section, "`_data`"), name)
                changes.append(f"removed `_data` entry {name!r} (this file was its only producer)")
            elif isinstance(entry["from"], str):
                entry["from"] = keep[0]
            else:
                for i in reversed(range(len(entry["from"]))):
                    if self.resolve(entry["from"][i]) == target:
                        delete_entry(entry["from"], i)
                changes.append(f"removed it from the producers of {name!r}")
        render = self.render_entries()
        for document in list(render or {}):
            if self.resolve(document) == target:
                delete_entry(self._writing(render, "`_render`"), document)
                changes.append("removed its `_render` entry")
        if changes:
            self.changed = True
        return changes, still

    def reregister(self, old: str, new: str) -> list[str]:
        """
        Points the config's entries for 'old' at 'new' (both relative to the
        config's folder): exact `_build.documents` entries, `_data` paths and
        `from:` lists, and `_render` keys. A file a glob built that the glob
        doesn't match under its new name gets an entry of its own, so it is
        still built. Returns what changed.
        """
        changes: list[str] = []
        target = self.resolve(old)

        def written(entry: str) -> str:
            # Keep the entry's own style: "./a.yml" stays "./b.yml".
            return f"./{new}" if str(entry).startswith("./") else new

        documents = self.build_documents(create=False)
        globbed = self.pattern_matching(old)
        if documents is not None:
            for i, entry in enumerate(list(documents)):
                entry = str(entry)
                if not any(c in entry for c in "*?[") and self.resolve(entry) == target:
                    self._writing(documents, "`_build.documents`")[i] = written(entry)
                    changes.append(f"`_build.documents`: `{entry}` is now `{written(entry)}`")
        if globbed and any(c in globbed for c in "*?[") and not self.pattern_matching(new):
            self._writing(self.build_documents(), "`_build.documents`").append(new)
            changes.append(f"added `{new}` to `_build.documents`: `{globbed}` built it, but doesn't match its new name")
        section = self.data_section(create=False)
        for name in list(section or {}):
            entry = section[name]
            if isinstance(entry, str) and self.resolve(entry) == target:
                self._writing(section, "`_data`")[name] = written(entry)
                changes.append(f"`_data` entry {name!r} now reads `{written(entry)}`")
                continue
            if not isinstance(entry, dict):
                continue
            path = entry.get("path")
            if path is not None and not self.producers(entry) and self.resolve(str(path)) == target:
                entry["path"] = written(str(path))
                changes.append(f"`_data` entry {name!r} now reads `{written(str(path))}`")
            found = entry.get("from")
            if isinstance(found, str) and self.resolve(found) == target:
                entry["from"] = written(found)
                changes.append(f"`_data` entry {name!r} now comes from `{written(found)}`")
            elif isinstance(found, list):
                for i, producer in enumerate(list(found)):
                    if self.resolve(str(producer)) == target:
                        found[i] = written(str(producer))
                        changes.append(f"`_data` entry {name!r} now comes from `{written(str(producer))}`")
        render = self.render_entries()
        if render is not None:
            for position, document in enumerate(list(render)):
                if self.resolve(str(document)) == target:
                    writing = self._writing(render, "`_render`")
                    value = writing[document]
                    writing.insert(position, written(str(document)), value)
                    del writing[document]
                    changes.append(f"`_render` entry `{document}` is now `{written(str(document))}`")
        if changes:
            self.changed = True
        return changes

    def reregister_folder(self, old: str, new: str) -> list[str]:
        """
        Points every entry under the folder 'old' at the folder 'new' (both
        relative to the config's folder): `_build.documents` paths and globs
        that start with it, `_data` paths and `from:` lists, `_render` keys and
        `_add.documents.template`. A file a glob elsewhere built that the glob
        doesn't match under its new path gets an entry of its own. Returns what changed.
        """
        changes: list[str] = []
        old_abs, new_abs = self.resolve(old), self.resolve(new)
        old_posix = pathlib.PurePosixPath(old).as_posix().rstrip("/")
        new_posix = pathlib.PurePosixPath(new).as_posix().rstrip("/")

        def moved(entry: Any) -> Optional[str]:
            """The entry pointed into 'new', keeping its "./" style, or None if it isn't under 'old'."""
            text = str(entry)
            dotted = text.startswith("./")
            bare = text.removeprefix("./")
            if any(c in bare for c in "*?["):
                if bare == old_posix or bare.startswith(old_posix + "/"):
                    out = new_posix + bare[len(old_posix):]
                else:
                    return None
            else:
                target = self.resolve(bare)
                if target != old_abs and old_abs not in target.parents:
                    return None
                out = (pathlib.PurePosixPath(new_posix) / target.relative_to(old_abs).as_posix()).as_posix().removesuffix("/.")
            return f"./{out}" if dotted else out

        # The files under 'old' that a glob not under 'old' builds, to check once the globs have moved.
        globbed = []
        if old_abs.is_dir():
            for f in sorted(old_abs.rglob("*")):
                if f.is_file():
                    rel = self.relative(f)
                    pattern = self.pattern_matching(rel)
                    if pattern and any(c in pattern for c in "*?[") and moved(pattern) is None:
                        globbed.append((rel, pattern))

        build = self.data.get("_build")
        documents = build.get("documents") if isinstance(build, dict) else None
        if isinstance(documents, str):
            if (to := moved(documents)) is not None:
                build["documents"] = to
                changes.append(f"`_build.documents`: `{documents}` is now `{to}`")
        elif isinstance(documents, list):
            for i, entry in enumerate(list(documents)):
                if (to := moved(entry)) is not None:
                    self._writing(documents, "`_build.documents`")[i] = to
                    changes.append(f"`_build.documents`: `{entry}` is now `{to}`")
        section = self.data_section(create=False)
        for name in list(section or {}):
            entry = section[name]
            if isinstance(entry, str):
                if (to := moved(entry)) is not None:
                    self._writing(section, "`_data`")[name] = to
                    changes.append(f"`_data` entry {name!r} now reads `{to}`")
                continue
            if not isinstance(entry, dict):
                continue
            path = entry.get("path")
            if path is not None and (to := moved(path)) is not None:
                entry["path"] = to
                changes.append(f"`_data` entry {name!r} now reads `{to}`")
            found = entry.get("from")
            if isinstance(found, str) and (to := moved(found)) is not None:
                entry["from"] = to
                changes.append(f"`_data` entry {name!r} now comes from `{to}`")
            elif isinstance(found, list):
                for i, producer in enumerate(list(found)):
                    if (to := moved(producer)) is not None:
                        found[i] = to
                        changes.append(f"`_data` entry {name!r} now comes from `{to}`")
        render = self.render_entries()
        if render is not None:
            for position, document in enumerate(list(render)):
                if (to := moved(document)) is not None:
                    writing = self._writing(render, "`_render`")
                    value = writing[document]
                    del writing[document]
                    writing.insert(position, to, value)
                    changes.append(f"`_render` entry `{document}` is now `{to}`")
        add = self.data.get("_add")
        rules = add.get("documents") if isinstance(add, dict) else None
        if isinstance(rules, dict) and rules.get("template") and (to := moved(rules["template"])) is not None:
            changes.append(f"`_add.documents.template`: `{rules['template']}` is now `{to}`")
            rules["template"] = to
        for rel, pattern in globbed:
            new_rel = new_posix + rel[len(old_posix):]
            if not self.pattern_matching(new_rel):
                self._writing(self.build_documents(), "`_build.documents`").append(new_rel)
                changes.append(f"added `{new_rel}` to `_build.documents`: `{pattern}` built it, but doesn't match its new path")
        if changes:
            self.changed = True
        return changes

    def dump(self) -> str:
        import io

        stream = io.StringIO()
        self.yaml.dump(self.data, stream)
        return stream.getvalue()

    def save(self) -> None:
        if self.changed:
            write_text_atomic(self.path, self.dump())
            self.text = self.path.read_text(encoding="utf-8")
            self.changed = False


# --- the project's own add rules (`_add`) ------------------------------------------


ADD_RULE_KEYS = {"name", "data", "template", "notes"}
ADD_PATTERN_FIELDS = {"n", "name"}


@dataclass
class AddRules:
    """
    How the project wants new documents added, from `_add: documents:` in its
    config, so that any `add` (ymproj's or an app's) continues it the same way:

        _add:
          documents:
            name: "DN{n:02d}-{name}"   # the file name: {n} the next number, {name} the name given
            data: "DN{n:02d}"          # each new document produces this data source
            template: _des/note.yml    # its starting text, with {{ new.* }} filled in
            notes: true                # start it with the data-source notes
    """

    name: Optional[str] = None
    data: Optional[str] = None
    template: Optional[pathlib.Path] = None
    notes: bool = False

    def patterns(self) -> list[str]:
        return [p for p in (self.name, self.data) if p]


def add_rules(config: "ProjectConfig") -> Optional[AddRules]:
    """The project's `_add` rules for documents, or None when it has none."""
    where = f"`_add` in {config.path.name}"
    section = config.data.get("_add")
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ScaffoldError(f"{where} must be a mapping, with `documents:` in it.")
    unknown = sorted(set(section) - {"documents"})
    if unknown:
        raise ScaffoldError(f"{where} has {', '.join(map(repr, unknown))}; only `documents` is known.")
    rules = section.get("documents")
    if rules is None:
        return None
    if not isinstance(rules, dict):
        raise ScaffoldError(f"`_add.documents` in {config.path.name} must be a mapping of {', '.join(sorted(ADD_RULE_KEYS))}.")
    unknown = sorted(set(rules) - ADD_RULE_KEYS)
    if unknown:
        raise ScaffoldError(
            f"`_add.documents` in {config.path.name} has {', '.join(map(repr, unknown))}; "
            f"the settings are {', '.join(sorted(ADD_RULE_KEYS))}."
        )
    found = AddRules(
        name=_pattern(rules.get("name"), "name", config),
        data=_pattern(rules.get("data"), "data", config),
        template=config.resolve(str(rules["template"])) if rules.get("template") else None,
        notes=bool(rules.get("notes", False)),
    )
    return found


def _pattern(value: Any, key: str, config: "ProjectConfig") -> Optional[str]:
    if value is None:
        return None
    where = f"`_add.documents.{key}` in {config.path.name}"
    if not isinstance(value, str) or not value:
        raise ScaffoldError(f"{where} must be a pattern like \"DN{{n:02d}}-{{name}}\".")
    try:
        fields = [f for _, f, _, _ in string.Formatter().parse(value) if f is not None]
    except ValueError as exc:
        raise ScaffoldError(f"{where} is not a valid pattern: {exc}.") from None
    unknown = sorted(set(fields) - ADD_PATTERN_FIELDS)
    if unknown:
        raise ScaffoldError(
            f"{where} uses {{{', '.join(unknown)}}}; a pattern can use {{n}} (the next number) and {{name}} (the name given)."
        )
    if "/" in value or "\\" in value:
        raise ScaffoldError(f"{where} names a file, not a folder: leave out the /.")
    return value


def _pattern_regex(pattern: str) -> re.Pattern:
    """A regex matching what 'pattern' produces, with groups n and name."""
    parts, seen = [], set()
    for literal, field_name, _, _ in string.Formatter().parse(pattern):
        parts.append(re.escape(literal))
        if field_name is None:
            continue
        if field_name in seen:
            parts.append(f"(?P={field_name})")
            continue
        seen.add(field_name)
        parts.append(r"(?P<n>\d+)" if field_name == "n" else r"(?P<name>.+?)")
    return re.compile("".join(parts))


def next_number(rules: AddRules, config: "ProjectConfig", build_dir: Optional[pathlib.Path]) -> int:
    """
    One more than the highest number already used: in the names of the
    project's documents (by the `name` pattern) and of its data sources (by
    the `data` pattern).
    """
    used = [0]
    if rules.data and "{n" in rules.data:
        regex = _pattern_regex(rules.data)
        for name in config.data_section(create=False) or {}:
            match = regex.fullmatch(str(name))
            if match:
                used.append(int(match["n"]))
    if rules.name and "{n" in rules.name:
        regex = _pattern_regex(rules.name)
        root = config.root
        for here, subfolders, names in root.walk():
            if here != root and any(here.glob("*" + PROJECT_SUFFIX)):
                subfolders[:] = []
                continue
            subfolders[:] = [s for s in subfolders if not _skipped_folder(here / s, root, build_dir)]
            for name in names:
                path = pathlib.Path(name)
                if path.suffix.lower() in DOCUMENT_SUFFIXES:
                    match = regex.fullmatch(path.stem)
                    if match:
                        used.append(int(match["n"]))
    return max(used) + 1


def apply_add_rules(event: "AddEvent", rules: AddRules, config: "ProjectConfig", build_dir: Optional[pathlib.Path]) -> None:
    """Names, numbers and registers a new document as the project's `_add` rules say."""
    stem = event.path.stem
    n = None
    if rules.name:
        match = _pattern_regex(rules.name).fullmatch(stem)
        if match:  # Already named the project's way (DN05-deck.yml): keep it.
            n = int(match["n"]) if "n" in match.groupdict() else None
            stem = match["name"] if "name" in match.groupdict() else stem
            event.vars["title"] = title_for(pathlib.Path(stem))
    if n is None and any("{n" in p for p in rules.patterns()):
        n = next_number(rules, config, build_dir)
    values = {"n": n, "name": stem}
    if rules.name:
        event.path = event.path.with_name(rules.name.format(**values) + event.path.suffix)
    if rules.data:
        data_name = rules.data.format(**values)
        check_name(data_name)
        event.role, event.data_name = "from", data_name
        event.vars["data_name"] = data_name
    event.notes = event.notes or rules.notes
    event.vars.update(n=n, name=stem)


def rule_template(event: "AddEvent", rules: AddRules) -> str:
    """The text of the project's template for a new document, with `{{ new.* }}` filled in."""
    template = rules.template
    if not template.is_file():
        raise ScaffoldError(f"The template {template} named in `_add.documents.template` does not exist.")
    values = {**event.vars, "file": event.path.name}
    return fill_placeholders(template.read_text(encoding="utf-8"), "new", values, str(template))


# --- adding a file ---------------------------------------------------------------


@dataclass
class AddEvent:
    """
    One `add`, passed to the add hooks.

    'path': the new file; a before_add hook may change it.
    'kind': "document" (.yml), "script" (.py) or "data" (with --data).
    'data_name', 'role': the --data / --from / --partial name, and "data",
        "from", "partial" or None.
    'notes': whether to write the data-source notes at the top.
    'vars': the template variables: `title`, `data_name`, `date`, `author`
        (and `n`, `name` under `_add` rules), and any a hook adds.
    'text': the file's text, set once the template step has run.
    """

    app: "Ymprint"
    project_root: pathlib.Path
    config_path: pathlib.Path
    path: pathlib.Path
    kind: FileKind
    data_name: Optional[str] = None
    role: Role = None
    notes: bool = False
    vars: dict = field(default_factory=dict)
    text: Optional[str] = None
    cancelled: bool = False
    cancel_reason: str = ""

    def cancel(self, reason: str = "") -> None:
        """Stops the add: nothing is written."""
        self.cancelled = True
        self.cancel_reason = reason


AddHook = Callable[[AddEvent], None]
TemplateHook = Callable[[AddEvent], Optional[str]]


@dataclass
class AddHooks:
    before_add: list[AddHook] = field(default_factory=list)
    add_template: list[TemplateHook] = field(default_factory=list)
    after_add: list[AddHook] = field(default_factory=list)


@dataclass
class AddResult:
    event: AddEvent
    written: Optional[pathlib.Path] = None
    # What was registered in the project config, one line each.
    registered: list[str] = field(default_factory=list)
    # How the file is already built, when it was not added to `_build.documents`.
    already_built: Optional[str] = None
    notes: list[str] = field(default_factory=list)
    # The file was an existing data file, registered as it is (nothing written).
    existing: bool = False
    # The project's schema file, when the document was pointed at it.
    schema: Optional[pathlib.Path] = None


def data_suffixes() -> list[str]:
    """The extensions ymprint has a data loader for (plugins can add more)."""
    from .data_sources import _EXTENSIONS, load_plugins

    load_plugins()
    return sorted(_EXTENSIONS)


def file_kind(path: pathlib.Path, role: Role) -> FileKind:
    """The kind of file 'path' is, by its extension, as `ym build` and the data loaders see it."""
    suffix = path.suffix
    if role == "data":
        try:
            loader_for(path)
        except DataSourceError:
            raise ScaffoldError(
                f"ymprint has no data loader for {path.name}: a data file must be one of "
                f"{', '.join(data_suffixes())}."
            ) from None
        return "data"
    if role == "partial" and suffix.lower() not in DOCUMENT_SUFFIXES:
        raise ScaffoldError(f"{path.name}: a partial is a document, so its file ends in .yml or .yaml.")
    if suffix in DOCUMENT_SUFFIXES:
        return "document"
    if suffix in SCRIPT_SUFFIXES:
        return "script"
    if suffix.lower() in DOCUMENT_SUFFIXES | SCRIPT_SUFFIXES:
        raise ScaffoldError(
            f"{path.name}: write the extension in lower case ({suffix.lower()}); "
            "`ym build` only recognises lower-case .yml, .yaml and .py."
        )
    raise ScaffoldError(f"{path.name} is not a document (.yml) or a script (.py).")


def check_name(name: str) -> None:
    if not name.isidentifier():
        raise ScaffoldError(f"{name!r} is not a valid data source name: use a Python identifier, like `frame`.")
    if name == YM_VAR:
        raise ScaffoldError(f"{YM_VAR!r} is reserved by ymprint; choose another data source name.")


def project_for(app: "Ymprint", config_path: pathlib.Path) -> Project:
    layers = (app.config_path,) if app.config_path is not None else ()
    return Project(root=config_path.parent, config_paths=(*layers, config_path))


def project_cli_name(app: "Ymprint") -> str:
    """The name of 'app''s project commands: `ymproj` for ymprint itself."""
    return "ymproj" if app.name == "ym" else app.name


def data_notes(app: "Ymprint", config_path: pathlib.Path, kind: FileKind) -> str:
    """The commented list of the project's data sources, with a usage hint for 'kind'."""
    project = project_for(app, config_path)
    sources = project.catalog().sources
    lines = [f"# Data sources in this project (from {config_path.name}):"]
    if not sources:
        lines.append(f"#   none yet: declare them with `{project_cli_name(app)} add --data NAME` or `--from NAME`.")
        return "\n".join(lines) + "\n"
    width = max(len(name) for name in sources)

    def rel(path: pathlib.Path) -> str:
        return pathlib.Path(path).relative_to(project.root, walk_up=True).as_posix()

    for name, source in sources.items():
        if source.producers:
            keys = export_keys(source.producers)
            exports = f": {', '.join(keys)}" if keys else ""
            lines.append(f"#   {name:<{width}} <- {', '.join(rel(p) for p in source.producers)}{exports}")
        else:
            lines.append(f"#   {name:<{width}} =  {rel(source.path)}")
    first = next(iter(sources))
    if kind == "script":
        lines.append(f'# Read one with {first} = data("{first}").')
    else:
        lines.append(
            f"# Use them as {{{{ {first} }}}} in text, ${first} in blocks, and {first} in _py / _hc."
        )
    return "\n".join(lines) + "\n"


def export_keys(producers: list[pathlib.Path]) -> list[str]:
    """The `_export` names of the documents among 'producers' (scripts can't be read for them)."""
    keys: list[str] = []
    for producer in producers:
        if producer.suffix.lower() not in DOCUMENT_SUFFIXES or not producer.is_file():
            continue
        try:
            data = YAML(typ="safe", pure=True).load(producer.read_text(encoding="utf-8"))
        except Exception:
            continue
        export = data.get("_export") if isinstance(data, dict) else None
        if isinstance(export, dict):
            keys.extend(str(k) for k in export if str(k) not in keys)
    return keys


PARTIAL_TEMPLATE = """\
# {title}.
# A partial: a document includes it with `_include: {data_name}`, and gives its
# parameters with `_include: {{path: {data_name}, with: {{name: value}}}}`.

# Its parameters, with their defaults. The comment on one describes it.
_vars: {{}}

# Its heading is a sub-heading of the one that holds the `_include`.
{title}:
  - >
    What the partial adds, at the place it is included.
"""

EXPORT_STUB = """\
# This document produces the data source `{data_name}` (its `from:` in {config_name}).
# Each entry of _export is written to it when the document renders, for example:
#   _export:
#     span: $L
#     section: "{{{{ design.B01.section }}}}"
_export: {{}}

"""

SCRIPT_TEMPLATE = '''\
"""{title}."""
from ymprint.project import data, publish

# Read a data source by name, for example:
#     design = data("design")
'''

PRODUCER_SCRIPT_TEMPLATE = '''\
"""{title}: produces the data source `{data_name}` (its `from:` in {config_name})."""
from ymprint.project import data, publish

# Read the data this script needs by name, for example:
#     design = data("design")

result = {{}}

publish("{data_name}", result)
'''

DATA_TEMPLATES = {
    ".json": "{{}}\n",
}

# Data formats ymproj cannot start an empty file in: the file must exist already.
BINARY_DATA_SUFFIXES = {".xlsx", ".xlsm"}

DATA_YAML_TEMPLATE = """\
# The data source `{data_name}` (declared in {config_name}).
# Documents read it as {{{{ {data_name} }}}} or ${data_name}; scripts with data("{data_name}").
"""


def builtin_template(event: AddEvent) -> str:
    """The text a new file starts with when no add_template hook gives one."""
    values = {**event.vars, "config_name": event.config_path.name}
    if event.kind == "data":
        if event.path.suffix.lower() in DOCUMENT_SUFFIXES:
            return DATA_YAML_TEMPLATE.format(**values)
        return DATA_TEMPLATES.get(event.path.suffix.lower(), "").format(**values)
    if event.kind == "script":
        template = PRODUCER_SCRIPT_TEMPLATE if event.role == "from" else SCRIPT_TEMPLATE
        return template.format(**values)
    if event.role == "partial":
        return PARTIAL_TEMPLATE.format(**values)
    starter = event.app.starter_document.format(title=values["title"])
    if event.role == "from":
        return EXPORT_STUB.format(**values) + starter
    return starter


def title_for(path: pathlib.Path) -> str:
    """A title from a file name: `beam_check` -> `Beam check`."""
    title = " ".join(path.stem.replace("_", " ").replace("-", " ").split())
    return title[:1].upper() + title[1:] if title else "Untitled"


def add_file(
    app: "Ymprint",
    config_path: pathlib.Path,
    path: pathlib.Path,
    *,
    data_name: Optional[str] = None,
    role: Role = None,
    notes: bool = False,
    build: bool = True,
    schema: bool = True,
    on_written: Optional[Callable[["AddResult"], None]] = None,
) -> AddResult:
    """
    Creates 'path' in the project of 'config_path' and registers it: as data
    source 'data_name' (role "data"), as a producer of it (role "from"), as
    the partial 'data_name' (role "partial": a document that `_include:
    data_name` builds in place; the `_add` rules don't apply), or in
    `_build.documents` (unless 'build' is False). Runs the app's add hooks, then
    those the project config names in `_hooks`.
    Raises ScaffoldError, with nothing written, when the file exists or cannot
    be registered. 'on_written' is called with the result once the file and
    config are written, before the after_add hooks run.

    An existing file with role "data" (a spreadsheet made elsewhere, say) is
    registered as it is: nothing is written and no add hooks run.

    With 'schema', a new YAML document starts with a line that points editors at
    the project's `<app>.schema.json`, which is written (or refreshed) at the
    project root.
    """
    config_path = pathlib.Path(config_path).resolve()
    if (data_name is None) != (role is None):
        raise ValueError("'data_name' and 'role' go together.")
    if data_name is not None:
        check_name(data_name)
    path = absolute(path)
    event = AddEvent(
        app=app,
        project_root=config_path.parent,
        config_path=config_path,
        path=path,
        kind=file_kind(path, role),
        data_name=data_name,
        role=role,
        notes=notes,
        vars={
            "title": title_for(path), "data_name": data_name,
            "date": datetime.date.today().isoformat(), "author": author_name(),
        },
    )
    config = ProjectConfig(config_path)
    relative = config.relative(path)  # raises when it is outside the project
    rules = add_rules(config) if role is None and event.kind == "document" else None
    hooks = with_add_hooks(app.add_hooks, project_for(app, config_path).config_paths)
    if role == "data" and path.is_file():
        config.register_data(data_name, relative)
        config.save()
        result = AddResult(event, written=path, existing=True, notes=list(config.notes))
        result.registered.append(f"`_data`: {data_name}: {relative}")
        if on_written is not None:
            on_written(result)
        return result
    if path.exists():
        hint = " To use an existing data file, add it with --data NAME." if role is None else ""
        raise ScaffoldError(f"{path} already exists; {project_cli_name(app)} add only creates new files.{hint}")
    if role == "data" and path.suffix.lower() in BINARY_DATA_SUFFIXES:
        raise ScaffoldError(
            f"{project_cli_name(app)} add can't start an empty {path.suffix} file. Make {path.name} in Excel or "
            f"LibreOffice, then run this again to register it."
        )

    if rules is not None:
        project = project_for(app, config_path)
        apply_add_rules(event, rules, config, resolve_build_dir(project.config_paths, project.root))
    for hook in hooks.before_add:
        hook(event)
        if event.cancelled:
            return AddResult(event, notes=[event.cancel_reason or "The add was cancelled by a hook."])
    event.path = absolute(event.path)
    event.kind = file_kind(event.path, event.role)
    relative = config.relative(event.path)
    if event.path.exists():
        raise ScaffoldError(f"{event.path} already exists; {project_cli_name(app)} add only creates new files.")

    result = AddResult(event)
    # Register first, in memory, so a clash stops the add before anything is written.
    if event.role in ("data", "partial"):
        config.register_data(event.data_name, relative)
        result.registered.append(f"`_data`: {event.data_name}: {relative}")
    elif event.role == "from":
        config.register_producer(event.data_name, relative)
        result.registered.append(f"`_data`: {event.data_name}: from: {relative}")
    elif build:
        already = config.register_document(relative)
        if already is None:
            result.registered.append(f"`_build.documents`: {relative}")
            if event.kind == "script":
                result.notes.append(
                    f"`ym build` will run {relative} as a step. For a module that is only imported, "
                    "take it out with `remove` (or add it with --no-build)."
                )
        else:
            result.already_built = already

    text = None
    for hook in hooks.add_template:
        text = hook(event)
        if text is not None:
            break
    if text is None and rules is not None and rules.template is not None and event.kind == "document":
        text = rule_template(event, rules)
    if text is None:
        text = builtin_template(event)
    if event.notes:
        if event.kind == "data" and event.path.suffix.lower() not in DOCUMENT_SUFFIXES:
            result.notes.append(f"No data-source notes in {event.path.name}: its format has no comments.")
        else:
            notes_text = data_notes(app, config_path, event.kind)
            if event.kind == "script":
                text = _after_docstring(text, notes_text)
            elif event.role == "partial":
                # After its opening comment, which `ym partial` shows as what it is.
                about, _, rest = text.partition("\n\n")
                text = f"{about}\n\n{notes_text}\n{rest}"
            else:
                text = notes_text + "\n" + text
    if schema and event.kind == "document" and event.path.suffix.lower() in DOCUMENT_SUFFIXES:
        text = _point_at_schema(app, config_path.parent, event.path, text, result)
    event.text = text

    if event.path.exists():
        raise ScaffoldError(f"{event.path} already exists; {project_cli_name(app)} add only creates new files.")
    write_text_atomic(event.path, text)
    result.written = event.path
    config.save()
    result.notes.extend(config.notes)
    if on_written is not None:
        on_written(result)

    for hook in hooks.after_add:
        hook(event)
    return result


def _point_at_schema(app: "Ymprint", root: pathlib.Path, path: pathlib.Path, text: str, result: AddResult) -> str:
    """'text' with a first line naming the project's schema file, which is written or refreshed."""
    from .schema import has_modeline, modeline, schema_file, write_schema_file

    if has_modeline(text):
        return text
    target = schema_file(app, root)
    try:
        write_schema_file(app, target)
    except Exception as exc:  # the document matters more than the editor support
        result.notes.append(f"No editor schema: writing {target.name} failed ({exc}).")
        return text
    result.schema = target
    return modeline(path, target) + text


def _after_docstring(text: str, notes: str) -> str:
    """Puts 'notes' after a script's leading docstring, if it has one."""
    match = re.match(r'(\s*(?:"""|\'\'\').*?(?:"""|\'\'\')\s*\n)', text, re.S)
    if match:
        return match.group(1) + notes + "\n" + text[match.end():]
    return notes + "\n" + text


# --- removing a file -------------------------------------------------------------


@dataclass
class RemoveResult:
    relative: str
    changes: list[str]
    # The `_build.documents` glob that still builds the file, if any.
    still_built_by: Optional[str]
    # The steps whose last build read data this file produced, or the data it is.
    readers: list[str]
    notes: list[str]


def remove_file(app: "Ymprint", config_path: pathlib.Path, path: pathlib.Path) -> RemoveResult:
    """
    Takes 'path' out of the project config of 'config_path' (but does not
    delete it). Readers are found from the last build's records.
    """
    config = ProjectConfig(pathlib.Path(config_path))
    relative = config.relative(pathlib.Path(path))
    target = config.resolve(relative)
    project = project_for(app, config.path)
    names = set()
    for name, source in project.catalog().sources.items():
        if target in source.producers or (not source.producers and source.path == target):
            names.add(name)
    changes, still = config.unregister(relative)
    config.save()
    return RemoveResult(relative, changes, still, readers_of(project, names, exclude=relative), config.notes)


# --- renaming a file -------------------------------------------------------------


@dataclass
class RenameResult:
    old: str
    new: str
    changes: list[str]
    notes: list[str]


def rename_file(app: "Ymprint", config_path: pathlib.Path, path: pathlib.Path, to: pathlib.Path) -> RenameResult:
    """
    Moves 'path' to 'to' (which must not exist) and points the project config's
    entries for it at the new name: `_build.documents`, `_data` and `from:`
    lists, and `_render`. The config is only saved once the file has moved.
    """
    config = ProjectConfig(pathlib.Path(config_path))
    source = absolute(pathlib.Path(path))
    target = absolute(pathlib.Path(to))
    if not source.is_file():
        raise ScaffoldError(f"{source} is not a file")
    if target.exists() and not _same_file(source, target):
        raise ScaffoldError(f"{target.name} already exists in {target.parent}")
    old, new = config.relative(source), config.relative(target)
    if new.startswith("../"):
        raise ScaffoldError(f"{new} is outside the project")
    changes = config.reregister(old, new)
    target.parent.mkdir(parents=True, exist_ok=True)
    source.rename(target)
    config.save()
    return RenameResult(old, new, changes, config.notes)


def rename_folder(app: "Ymprint", config_path: pathlib.Path, path: pathlib.Path, to: pathlib.Path) -> RenameResult:
    """
    Moves the folder 'path' to 'to' (which must not exist) and points the
    project config's entries under it at the new path. The config is only
    saved once the folder has moved.
    """
    config = ProjectConfig(pathlib.Path(config_path))
    source = absolute(pathlib.Path(path))
    target = absolute(pathlib.Path(to))
    if not source.is_dir():
        raise ScaffoldError(f"{source} is not a folder")
    if source.resolve() == config.root:
        raise ScaffoldError("That is the project's own folder; rename it outside YmStudio or ymproj.")
    if config.path.resolve().is_relative_to(source.resolve()):
        raise ScaffoldError(f"{source.name} holds the project config")
    if target.exists() and not _same_file(source, target):
        raise ScaffoldError(f"{target.name} already exists in {target.parent}")
    if target.resolve().is_relative_to(source.resolve()) and not _same_file(source, target):
        raise ScaffoldError(f"{source.name} can't move into itself")
    old, new = config.relative(source), config.relative(target)
    if new.startswith("../"):
        raise ScaffoldError(f"{new} is outside the project")
    changes = config.reregister_folder(old, new)
    notes = []
    if any(source.rglob("*.py")):
        notes.append(
            f"{old} holds Python files: a `_py` block or module that imports from it "
            f"(import {old.replace('/', '.')}...) needs its new name."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    source.rename(target)
    config.save()
    return RenameResult(old, new, changes, notes + config.notes)


@dataclass
class BlockResult:
    code: str
    data_name: str
    partial: str
    params: list[str]
    changes: list[str]
    notes: list[str]


def add_block(app: "Ymprint", config_path: pathlib.Path, partial: pathlib.Path, code: str) -> BlockResult:
    """
    Makes the partial at 'partial' a block named 'code' (`_beamcheck`): a `_blocks`
    entry naming its `_data` name, which is added (after the file's name) if the
    project doesn't declare it yet. Refreshes the project's schema file, if it has one.
    """
    from .blocks.registry import BLOCK_CODE_PATTERN, RESERVED_CODES
    from .partial_blocks import PartialBlockError, block_model
    from .partials import describe
    from .errors import IncludeError

    config = ProjectConfig(pathlib.Path(config_path))
    source = absolute(pathlib.Path(partial))
    if not code.startswith("_"):
        code = "_" + code
    if not BLOCK_CODE_PATTERN.match(code):
        raise ScaffoldError(
            f"{code!r} isn't a block code: an underscore, then letters and digits only (`_beamcheck`). "
            "A second underscore would start the block's id."
        )
    if code in RESERVED_CODES:
        raise ScaffoldError(f"{code} is one of ymprint's own keys. Choose another code.")
    if code in app.render_blocks():
        raise ScaffoldError(f"{code} is already a block (built in, or from an installed plugin). Choose another code.")
    blocks = config.blocks_section(create=False)
    if blocks is not None and code in blocks:
        raise ScaffoldError(f"{code} is already a block of this project, made from {blocks[code]}.")
    if not source.is_file():
        raise ScaffoldError(f"{source} is not a file")
    from .partials import looks_like_partial

    if not looks_like_partial(source):
        raise ScaffoldError(
            f"{source.name} doesn't look like a partial: a block is made from a .yml file with content "
            "(a list, `_content`, or headings), usually with `_vars` for its parameters."
        )
    relative = config.relative(source)
    try:
        info = describe(source)
        block_model(info, code)
    except (IncludeError, PartialBlockError) as exc:
        raise ScaffoldError(str(exc)) from None

    changes = []
    section = config.data_section(create=False)
    name = None
    for key in section or {}:
        entry = section[key]
        path = entry if isinstance(entry, str) else entry.get("path") if isinstance(entry, dict) else None
        if path is not None and not config.producers(entry) and config.resolve(path) == source.resolve():
            name = str(key)
            break
    if name is None:
        base = re.sub(r"\W", "_", source.stem).strip("_") or "partial"
        if base[0].isdigit():
            base = "p_" + base
        name, n = base, 2
        while section is not None and name in section:
            name, n = f"{base}_{n}", n + 1
        config.register_data(name, relative)
        changes.append(f"added `_data` entry {name!r}: {relative}")
    add_entry(config._writing(config.blocks_section(), "`_blocks`"), code, name)
    config.changed = True
    changes.append(f"added the block {code}, made from {name}")
    config.save()
    notes = list(config.notes)
    from .schema import schema_file, write_schema_file

    target = schema_file(app, config.root)
    if target.is_file():
        try:
            if write_schema_file(app, target):
                notes.append(f"Updated {target.name}, so editors offer {code}.")
        except Exception as exc:  # noqa: BLE001 - the block works; only the editors' hint is stale
            notes.append(f"Couldn't update {target.name}: {exc}")
    return BlockResult(code, name, relative, [p.name for p in info.params], changes, notes)


def remove_block(app: "Ymprint", config_path: pathlib.Path, code: str) -> BlockResult:
    """Takes the block 'code' out of `_blocks`. Its partial and `_data` entry stay."""
    config = ProjectConfig(pathlib.Path(config_path))
    if not code.startswith("_"):
        code = "_" + code
    blocks = config.blocks_section(create=False)
    if blocks is None or code not in blocks:
        known = ", ".join(map(str, blocks or {})) or "none"
        raise ScaffoldError(f"{code} isn't a block of this project (its blocks: {known}).")
    name = str(blocks[code])
    delete_entry(config._writing(blocks, "`_blocks`"), code)
    if not len(blocks):
        del config.data["_blocks"]
    config.changed = True
    config.save()
    from .schema import schema_file, write_schema_file

    target = schema_file(app, config.root)
    if target.is_file():
        try:
            write_schema_file(app, target)
        except Exception:  # noqa: BLE001
            pass
    return BlockResult(code, name, "", [], [f"removed the block {code}"], list(config.notes))


def _same_file(a: pathlib.Path, b: pathlib.Path) -> bool:
    """The same file under another case of its name, on a disk that ignores case."""
    try:
        return a.samefile(b)
    except OSError:
        return False


def readers_of(project: Project, names: set[str], exclude: str = "") -> list[str]:
    """The steps whose last recorded build read any of the data sources 'names'."""
    if not names:
        return []
    records_path = resolve_build_dir(project.config_paths, project.root) / ".ym" / "deps.json"
    try:
        records = json.loads(records_path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    found = []
    for step_id, record in (records.get("steps") or {}).items():
        read = sorted(names & set(record.get("data", [])))
        if read and step_id != exclude:
            found.append(f"{step_id} (reads {', '.join(read)})")
    return sorted(found)


# --- the documents an author can edit ---------------------------------------------


@dataclass
class Eligible:
    """The files `edit` offers, and the folders that hold any of them."""

    root: pathlib.Path
    files: set[pathlib.Path]
    build_dir: Optional[pathlib.Path] = None

    def has_files(self, folder: pathlib.Path) -> bool:
        folder = folder.resolve()
        return any(folder in f.parents for f in self.files)

    def listing(self, folder: pathlib.Path) -> tuple[list[tuple[pathlib.Path, bool]], list[pathlib.Path]]:
        """(subfolders with whether they hold eligible files, eligible files) directly in 'folder'."""
        folder = folder.resolve()
        subfolders = set()
        files = []
        for f in self.files:
            if f.parent == folder:
                files.append(f)
            elif folder in f.parents:
                subfolders.add(folder / f.relative_to(folder).parts[0])
        others = []
        try:
            for child in folder.iterdir():
                if child.is_dir() and child not in subfolders and not _skipped_folder(child, self.root, self.build_dir):
                    others.append(child)
        except OSError:
            pass
        folders = [(f, True) for f in subfolders] + [(f, False) for f in others]
        return sorted(folders, key=lambda item: item[0].name.lower()), sorted(files, key=lambda p: p.name.lower())


def _skipped_folder(folder: pathlib.Path, root: pathlib.Path, build_dir: Optional[pathlib.Path] = None) -> bool:
    name = folder.name
    return name.startswith(".") or name in SKIPPED_FOLDERS or (build_dir is not None and folder == build_dir)


def _looks_like_document(path: pathlib.Path) -> bool:
    from ruamel.yaml import YAML as _YAML

    try:
        data = _YAML(typ="safe", pure=True).load(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and bool(data)


def eligible_files(app: "Ymprint", config_path: pathlib.Path) -> Eligible:
    """
    The files `edit` offers: every build step (`_build.documents`, `from:`
    producers, `_render` documents) that exists, and any other .yml under
    the project that parses to a non-empty mapping. Project configs, `_data`
    files, the build folder, hidden folders and nested projects are left out.
    """
    from .build import discover_steps

    config_path = pathlib.Path(config_path).resolve()
    project = project_for(app, config_path)
    root = project.root
    catalog = project.catalog()
    build_dir = resolve_build_dir(project.config_paths, root)
    data_files = {s.path for s in catalog.sources.values() if not s.producers and s.path is not None}
    try:
        rules = add_rules(ProjectConfig(config_path))
    except ScaffoldError:
        rules = None
    if rules is not None and rules.template is not None:
        data_files.add(rules.template)  # a template, not a document to edit
    files = {p for p in discover_steps(project, catalog, strict=False)}

    for here, subfolders, names in root.walk():
        if here != root and any(here.glob("*" + PROJECT_SUFFIX)):
            subfolders[:] = []
            continue
        subfolders[:] = [s for s in subfolders if not _skipped_folder(here / s, root, build_dir)]
        for name in names:
            path = (here / name).resolve()
            if path.suffix.lower() not in DOCUMENT_SUFFIXES or name.endswith(PROJECT_SUFFIX):
                continue
            if path in data_files or path in files:
                continue
            if _looks_like_document(path):
                files.add(path)
    files = {f for f in files if f not in data_files and not f.name.endswith(PROJECT_SUFFIX)}
    return Eligible(root, files, build_dir)


# --- the schema, for editors ------------------------------------------------------------


@dataclass
class SchemaPlan:
    """What `ymproj schema` does: the schema file, and the documents to point at it."""

    schema: pathlib.Path
    # Documents with no schema line yet, and ones that have one (left as they are).
    missing: list[pathlib.Path] = field(default_factory=list)
    pointed: list[pathlib.Path] = field(default_factory=list)


def schema_documents(app: "Ymprint", config_path: pathlib.Path) -> list[pathlib.Path]:
    """
    The project's ymprint documents, for its schema: every .yml or .yaml that
    `edit` offers (build steps and other documents) and the partials its
    `_data` names. Other data files, the project config and nested projects are
    left out.
    """
    from .partials import partials_in

    config_path = pathlib.Path(config_path).resolve()
    files = {f for f in eligible_files(app, config_path).files if f.suffix.lower() in DOCUMENT_SUFFIXES}
    files |= {p.resolve() for p in partials_in(project_for(app, config_path).catalog()).values()}
    return sorted(f for f in files if f.is_file())


def plan_schema(app: "Ymprint", config_path: pathlib.Path) -> SchemaPlan:
    """Which of the project's documents lack the line that points editors at its schema."""
    from .schema import has_modeline, schema_file

    config_path = pathlib.Path(config_path).resolve()
    plan = SchemaPlan(schema_file(app, config_path.parent))
    for path in schema_documents(app, config_path):
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        (plan.pointed if has_modeline(text) else plan.missing).append(path)
    return plan


def add_schema_line(path: pathlib.Path, schema: pathlib.Path) -> None:
    """Puts the schema line first in 'path', keeping its byte-order mark and line endings."""
    from .schema import modeline

    raw = path.read_bytes()
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    body = raw[len(bom):]
    newline = b"\r\n" if b"\r\n" in body else b"\n"
    line = modeline(path, schema).rstrip("\n").encode("utf-8") + newline
    import safer

    with safer.open(path, "wb", temp_file=True) as file:
        file.write(bom + line + body)


def apply_schema(app: "Ymprint", plan: SchemaPlan) -> bool:
    """Writes or refreshes the schema file, then points the planned documents at it. True if the schema file changed."""
    from .schema import write_schema_file

    written = write_schema_file(app, plan.schema)
    for path in plan.missing:
        add_schema_line(path, plan.schema)
    return written


# --- listing ----------------------------------------------------------------------


@dataclass
class ListedStep:
    id: str
    kind: str
    origin: str
    status: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class ListedSource:
    name: str
    origin: str
    produced: bool
    exists: bool
    # Shaped like content (a partial, edited as a document) rather than data.
    partial: bool = False


@dataclass
class ProjectListing:
    root: pathlib.Path
    config_path: pathlib.Path
    steps: list[ListedStep]
    sources: list[ListedSource]
    # Set when the build cannot be planned (a missing file, an empty glob).
    problem: Optional[str] = None


def list_project(app: "Ymprint", config_path: pathlib.Path) -> ProjectListing:
    """The project's steps, with their status from a dry-run build, and its data sources."""
    from .build import Build, discover_steps
    from .fanout import render_specs
    from .partials import looks_like_partial

    config_path = pathlib.Path(config_path).resolve()
    project = project_for(app, config_path)
    catalog = project.catalog()
    root = project.root

    def rel(path: pathlib.Path) -> str:
        return pathlib.Path(path).relative_to(root, walk_up=True).as_posix()

    sources = []
    for name, source in catalog.sources.items():
        files = source.files()
        origin = ", ".join(rel(p) for p in source.producers) if source.producers else rel(source.path)
        partial = not source.producers and source.path is not None and looks_like_partial(source.path)
        sources.append(ListedSource(name, origin, bool(source.producers), all(f.exists() for f in files), partial))

    statuses: dict[str, tuple[str, list[str]]] = {}
    problem = None
    try:
        build = Build(app, root, dry_run=True)
        for result in build.run().results:
            label = "would build" if result.status == "planned" else result.status
            statuses[result.step.id] = (label, result.reasons)
    except Exception as exc:  # A broken project still lists what it declares.
        problem = str(exc)

    origins: dict[pathlib.Path, list[str]] = {}
    config = ProjectConfig(config_path)
    for path in discover_steps(project, catalog, strict=False):
        origins[path] = []
        if config.pattern_matching(rel(path)) is not None:
            origins[path].append("_build")
    for source in catalog.sources.values():
        for producer in source.producers:
            origins.setdefault(producer, []).append(f"from: {source.name}")
    for document in render_specs(project.config_paths):
        origins.setdefault(document, []).append("_render")

    steps = []
    for path, why in sorted(origins.items(), key=lambda item: rel(item[0])):
        step_id = rel(path)
        kind = "script" if path.suffix in SCRIPT_SUFFIXES else "document"
        if not path.exists():
            status, reasons = "missing", []
        else:
            status, reasons = statuses.get(step_id, ("unknown", []))
        steps.append(ListedStep(step_id, kind, ", ".join(why) or "_build", status, reasons))
    return ProjectListing(root, config_path, steps, sources, problem)
