"""
The project's root folder on `sys.path` while ymprint renders one of its
documents (`ym convert`, `ym build`, `ym live` and the editors' daemon), so a
`_py` block (or a hook) can import the project's own modules, as a script run
from the root could.

- The root goes first, as Python puts a script's own folder first. A module at
  the root named like a standard or installed one would be imported in its
  place: that is warned about, once per root.
- Before each render the project's modules are forgotten, so an edited one is
  imported again rather than kept from an earlier render.
- One root at a time: a render in another project takes the previous root off.
- What a render imported from the project is known (:func:`project_modules`),
  so `ym build` can record it as an input and live mode can watch it.

A virtual environment inside the project folder isn't the project's: modules
under `sys.prefix` or in a `site-packages` folder are never forgotten or recorded.
"""
from __future__ import annotations

import functools
import importlib.machinery
import os
import importlib.util
import pathlib
import sys
from typing import Callable, Optional

_added: Optional[str] = None  # the root this module put on sys.path
_warned: set[str] = set()

#: Where clash warnings go; stderr unless an app or test redirects it.
warn: Callable[[str], None] = lambda message: print(message, file=sys.stderr)


def project_root(source: pathlib.Path) -> Optional[pathlib.Path]:
    """The root folder of the project 'source' is in, or None outside a project."""
    from .scaffold import find_project_config

    config = find_project_config(pathlib.Path(source).resolve().parent)
    return config.parent.resolve() if config is not None else None


def use_project_path(source: pathlib.Path) -> Optional[pathlib.Path]:
    """
    Before rendering 'source': its project's root first on sys.path (the last
    project's taken off), and the project's modules forgotten, so they are
    imported fresh. Returns the root, or None outside a project.
    """
    global _added
    root = project_root(source)
    wanted = str(root) if root is not None else None
    if _added is not None and _added != wanted:
        _forget(_added)
        _added = None
    if root is None:
        return None
    _forget_modules(root)
    if wanted not in sys.path:
        sys.path.insert(0, wanted)
        _added = wanted
    elif sys.path[0] != wanted and wanted == _added:
        sys.path.remove(wanted)
        sys.path.insert(0, wanted)
    _warn_clashes(root)
    return root


def is_project_file(path: pathlib.Path, root: pathlib.Path) -> bool:
    """'path' is the project's own code: under 'root', not in an environment or installed package."""
    try:
        path = path.resolve()
        path.relative_to(root)
    except (OSError, ValueError):
        return False
    if any(part in ("site-packages", "dist-packages") for part in path.parts):
        return False
    for prefix in {sys.prefix, sys.exec_prefix, sys.base_prefix}:
        try:
            path.relative_to(pathlib.Path(prefix).resolve())
            return False
        except ValueError:
            pass
    return True


def _base(name: str) -> Optional[pathlib.Path]:
    """The folder module 'name' was imported from: where its top-level module or package is."""
    top = sys.modules.get(name.split(".")[0])
    file = getattr(top, "__file__", None)
    if not file:
        return None
    path = pathlib.Path(file).resolve()
    return path.parent.parent if path.name == "__init__.py" else path.parent


def _ours(name: str, module, root: pathlib.Path, entries: Callable[[], set[pathlib.Path]]) -> bool:
    """
    'module' is one of the project's: its file is the project's, and it came in
    through the root (or a build script's folder), not through a folder that is on
    sys.path for another reason, such as an editable install's `src/` inside the project.
    'entries' gives sys.path, resolved (:func:`_entries`), when it is needed.
    """
    file = getattr(module, "__file__", None)
    # Most modules are nowhere near the project: a quick look at the text first.
    if not isinstance(file, str) or not _near(file, root) or not is_project_file(pathlib.Path(file), root):
        return False
    base = _base(name)
    return base is None or base == root or base not in entries()


def _near(file: str, root: pathlib.Path) -> bool:
    """
    'file' is under 'root' as written. Modules are imported through the resolved
    root ymprint puts on sys.path (or a folder under it), so their paths begin with it.
    """
    return file.startswith(os.path.join(str(root), ""))


def _entries() -> set[pathlib.Path]:
    found = set()
    for entry in sys.path:
        try:
            found.add(pathlib.Path(entry or ".").resolve())
        except OSError:
            pass
    return found


def _project_items(root: pathlib.Path) -> list[tuple[str, object]]:
    entries = functools.cache(_entries)  # resolved once, and only if a module needs it
    return [(n, m) for n, m in list(sys.modules.items()) if _ours(n, m, root, entries)]


def project_modules(root: pathlib.Path) -> set[pathlib.Path]:
    """The files of the project's modules imported now (after a render: what it imported)."""
    return {pathlib.Path(m.__file__).resolve() for _, m in _project_items(root)}


def clashes(root: pathlib.Path) -> list[tuple[str, str]]:
    """
    Names at 'root' that Python already has, as (name, kind):

    - "module" (name.py) or "package" (a folder with __init__.py): the project's
      hides the standard or installed one, from the document and from ymprint
      or a library that imports it.
    - "folder" (a folder of modules without __init__.py, a namespace package):
      the other one hides the project's, since a namespace package loses to any
      module or package of the name, wherever it is on sys.path. `import name.mod`
      fails ("'name' is not a package"), or finds the installed one's module.
    """
    others = [p for p in sys.path if p and pathlib.Path(p).resolve() != root]
    found: dict[str, str] = {p.stem: "module" for p in root.glob("*.py") if p.stem.isidentifier()}
    for d in root.iterdir():
        if not d.is_dir() or not d.name.isidentifier() or d.name in found or _not_code(d):
            continue
        if (d / "__init__.py").is_file():
            found[d.name] = "package"
        elif _has_modules(d):
            found[d.name] = "folder"
    hidden = []
    for name, kind in sorted(found.items()):
        if name in sys.stdlib_module_names or name in sys.builtin_module_names:
            hidden.append((name, kind))
            continue
        try:
            spec = importlib.machinery.PathFinder.find_spec(name, others)
        except (ImportError, ValueError):
            spec = None
        # A namespace package elsewhere doesn't beat the project's folder: only a real module does.
        if spec is not None and (kind != "folder" or spec.origin not in (None, "namespace")):
            hidden.append((name, kind))
    return hidden


def _not_code(folder: pathlib.Path) -> bool:
    """Folders that aren't the project's modules: environments, caches, build output."""
    return (
        folder.name.startswith((".", "_"))
        or folder.name in {"build", "dist", "node_modules", "site-packages"}
        or (folder / "pyvenv.cfg").exists()
    )


def _has_modules(folder: pathlib.Path) -> bool:
    """'folder' holds Python modules, itself or in a folder below (two levels at most)."""
    return any(folder.glob("*.py")) or any(folder.glob("*/*.py"))


def _warn_clashes(root: pathlib.Path) -> None:
    if str(root) in _warned:
        return
    _warned.add(str(root))
    hidden = clashes(root)
    hiding = [f"{n}.py" if k == "module" else f"{n}/" for n, k in hidden if k != "folder"]
    if hiding:
        one = len(hiding) == 1
        warn(
            f"Warning: {', '.join(hiding)} in the project folder {root} "
            f"{'has the name' if one else 'have the names'} of {'a module' if one else 'modules'} Python already has. "
            "A document's `import` gets the project's instead, and so may ymprint or a library it uses. "
            "Rename it, or move it into a folder (a package, with an __init__.py) of the project's own."
        )
    for name, kind in hidden:
        if kind == "folder":
            warn(
                f"Warning: the folder {name}/ in the project folder {root} has no __init__.py, and Python "
                f"already has a module named {name}, which is imported in its place: `import {name}.<module>` "
                f"fails or finds the other one's. Add an empty {name}/__init__.py (the project's folder then "
                f"comes first), or rename the folder."
            )


def _forget_modules(root: pathlib.Path) -> None:
    for name, _ in _project_items(root):
        module = sys.modules.pop(name)
        # Its bytecode too: Python trusts a .pyc while the source's mtime (in whole
        # seconds) and size match, so an edit within the same second that keeps the
        # size (6 to 7) would be missed. Python writes it again on import.
        try:
            cached = getattr(module, "__cached__", None) or importlib.util.cache_from_source(module.__file__)
            pathlib.Path(cached).unlink(missing_ok=True)
        except (OSError, ValueError, NotImplementedError, TypeError):
            pass


def _forget(root: str) -> None:
    """Takes 'root' off sys.path and drops the modules imported from under it."""
    while root in sys.path:
        sys.path.remove(root)
    _forget_modules(pathlib.Path(root))


def reset() -> None:
    """Takes off the root this module added, and forgets the warnings (for tests)."""
    global _added
    if _added is not None:
        _forget(_added)
    _added = None
    _warned.clear()
