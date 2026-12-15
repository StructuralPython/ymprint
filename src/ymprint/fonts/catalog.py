"""
Finding font files and reading what they are.

A catalog is a list of faces, one per font in a file (a .ttc collection holds
several). Faces are read with fontTools, which only parses the few small tables
needed here (name, OS/2, head, post, fvar), so a scan of a few thousand system
fonts takes a second or two. What a scan reads is cached on disk by each file's
path, modified time and size, so later scans only read new or changed files.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

FONT_EXTENSIONS = (".ttf", ".otf", ".ttc", ".otc")
# Bumped when FontFace changes, so an old cache is read again from the files.
CACHE_VERSION = 1


@dataclass
class FontFace:
    """One font: a face of a family, in a file (and at an index in a collection)."""

    path: str
    index: int
    family: str
    style: str
    full_name: str
    ps_name: str
    weight: int = 400
    bold: bool = False
    italic: bool = False
    fixed_pitch: bool = False
    # "truetype", "cff" (PostScript outlines, converted to TrueType when used)
    # or "cff2" (variable PostScript outlines, which can't be used).
    outlines: str = "truetype"
    # Variation axes, {tag: [min, default, max]}; empty for a static font.
    axes: dict = field(default_factory=dict)
    # False when the font's licence (OS/2 fsType) forbids embedding it in a PDF.
    embeddable: bool = True

    @property
    def variable(self) -> bool:
        return bool(self.axes)

    @property
    def extension(self) -> str:
        return pathlib.Path(self.path).suffix.lower()

    @property
    def usable(self) -> bool:
        return self.embeddable and self.outlines != "cff2"

    def format_label(self) -> str:
        """The file's format, as `ym fonts` shows it."""
        ext = self.extension
        if self.outlines == "truetype":
            kind = {".ttc": "TrueType collection .ttc", ".otc": "TrueType collection .otc",
                    ".otf": "OpenType .otf (TrueType outlines)"}.get(ext, "TrueType .ttf")
        else:
            kind = {".ttc": "collection .ttc", ".otc": "collection .otc"}.get(ext, f"OpenType {ext}")
            kind += " (PostScript outlines)"
        return kind + (", variable" if self.variable else "")

    def problem(self) -> Optional[str]:
        """Why ymprint can't use this font, or None when it can."""
        if not self.embeddable:
            return "its licence doesn't allow embedding it in a PDF"
        if self.outlines == "cff2":
            return "it is a variable font with PostScript (CFF2) outlines, which ymprint can't embed"
        return None


def normalize(name: str) -> str:
    """A name for matching: lower case, without spaces, hyphens or underscores."""
    return "".join(ch for ch in name.lower() if ch not in " -_")


# --- Where fonts are -------------------------------------------------------------

def system_font_dirs() -> list[pathlib.Path]:
    """The folders this operating system keeps fonts in, for all users and this one."""
    home = pathlib.Path.home()
    extra = [pathlib.Path(p) for p in os.environ.get("YMPRINT_FONT_DIRS", "").split(os.pathsep) if p]
    if sys.platform == "win32":
        windir = pathlib.Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs = [windir / "Fonts"]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(pathlib.Path(local) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs = [
            pathlib.Path("/System/Library/Fonts"),
            pathlib.Path("/Library/Fonts"),
            pathlib.Path("/Network/Library/Fonts"),
            home / "Library" / "Fonts",
        ]
    else:
        data_home = os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")
        data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        dirs = [pathlib.Path(data_home) / "fonts", home / ".fonts"]
        dirs += [pathlib.Path(d) / "fonts" for d in data_dirs.split(":") if d]
    return extra + dirs


def registered_font_files() -> list[pathlib.Path]:
    """
    Font files the operating system lists outside its font folders: on Windows,
    those in the registry's font lists; on Linux, those fontconfig (fc-list) knows.
    """
    files: list[pathlib.Path] = []
    if sys.platform == "win32":
        files += _windows_registry_fonts()
    elif sys.platform != "darwin" and shutil.which("fc-list"):
        try:
            out = subprocess.run(
                ["fc-list", "--format", "%{file}\n"],
                capture_output=True, text=True, timeout=20, check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        files += [pathlib.Path(line) for line in out.splitlines() if line.strip()]
    return [f for f in files if f.suffix.lower() in FONT_EXTENSIONS]


def _windows_registry_fonts() -> list[pathlib.Path]:
    import winreg  # Windows only

    fonts_dir = pathlib.Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    files = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(root, key_path)
        except OSError:
            continue
        with key:
            i = 0
            while True:
                try:
                    _, value, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                if isinstance(value, str) and value:
                    path = pathlib.Path(value)
                    files.append(path if path.is_absolute() else fonts_dir / path)
    return files


def _folder_signature(folder: str, entries: Optional[int] = None) -> list:
    """
    A folder's modified time and number of entries: either changes when a file is
    added or removed (the time alone can be too coarse on some file systems).
    """
    if entries is None:
        entries = len(os.listdir(folder))
    return [os.stat(folder).st_mtime_ns, entries]


def walk_font_files(dirs: Iterable[pathlib.Path]) -> tuple[list[pathlib.Path], dict[str, list]]:
    """
    Returns the font files in 'dirs' and their subfolders, and the modified time
    of each folder walked (a folder's time changes when a file is added to it).
    """
    files: list[pathlib.Path] = []
    dir_times: dict[str, float] = {}
    for top in dirs:
        if not top.is_dir():
            continue
        for folder, subdirs, names in os.walk(top, followlinks=True):
            try:
                dir_times[folder] = _folder_signature(folder, len(names) + len(subdirs))
            except OSError:
                continue
            files += [pathlib.Path(folder) / n for n in names if n.lower().endswith(FONT_EXTENSIONS)]
    return files, dir_times


# --- Reading a font file ---------------------------------------------------------

def read_faces(path: pathlib.Path) -> list[FontFace]:
    """Returns the faces in the font file at 'path'; raises on a file that isn't a font."""
    from fontTools.ttLib import TTCollection, TTFont

    with open(path, "rb") as f:
        tag = f.read(4)
    if tag == b"ttcf":
        collection = TTCollection(str(path), lazy=True)
        try:
            return [_face(font, path, i) for i, font in enumerate(collection.fonts)]
        finally:
            collection.close()
    font = TTFont(str(path), lazy=True)
    try:
        return [_face(font, path, 0)]
    finally:
        font.close()


def _face(font, path: pathlib.Path, index: int) -> FontFace:
    name = font["name"]
    family = name.getBestFamilyName() or path.stem
    style = name.getBestSubFamilyName() or "Regular"
    full = name.getDebugName(4) or f"{family} {style}"
    ps = name.getDebugName(6) or full.replace(" ", "")
    weight, bold, italic, embeddable = 400, False, False, True
    if "OS/2" in font:
        os2 = font["OS/2"]
        weight = int(os2.usWeightClass)
        italic = bool(os2.fsSelection & 0x01)
        bold = bool(os2.fsSelection & 0x20)
        fs_type = int(os2.fsType)
        # ReportLab's own test: restricted-licence or bitmap-only fonts can't be embedded.
        embeddable = not (fs_type == 0x0002 or fs_type & 0x0300)
    if "head" in font:
        mac_style = font["head"].macStyle
        bold = bold or bool(mac_style & 0x01)
        italic = italic or bool(mac_style & 0x02)
    bold = bold or weight >= 600
    fixed = bool("post" in font and font["post"].isFixedPitch)
    if "glyf" in font:
        outlines = "truetype"
    elif "CFF2" in font:
        outlines = "cff2"
    else:
        outlines = "cff"
    axes = {}
    if "fvar" in font:
        axes = {a.axisTag: [a.minValue, a.defaultValue, a.maxValue] for a in font["fvar"].axes}
    return FontFace(
        path=str(path), index=index, family=family, style=style, full_name=full,
        ps_name=ps, weight=weight, bold=bold, italic=italic, fixed_pitch=fixed,
        outlines=outlines, axes=axes, embeddable=embeddable,
    )


# --- Catalogs --------------------------------------------------------------------

class FontCatalog:
    """
    The faces in a set of font folders (and single files), read once and kept
    up to date: refresh() reads only files that are new or changed since the
    last scan, and only when a folder's contents changed.
    """

    def __init__(self, dirs: Iterable[pathlib.Path], files: Iterable[pathlib.Path] = (),
                 cache_file: Optional[pathlib.Path] = None, list_files=None):
        self.dirs = [pathlib.Path(d) for d in dirs]
        self.extra_files = [pathlib.Path(f) for f in files]
        self.cache_file = cache_file
        # Called on each scan for files the OS lists outside the folders.
        self.list_files = list_files
        self._entries: dict[str, dict] = {}  # path -> {"mtime", "size", "faces" | "error"}
        self._dir_times: dict[str, list] = {}
        self._scanned = False
        self._faces: list[FontFace] = []
        self._load_cache()

    # The cache on disk ---------------------------------------------------------
    def _load_cache(self) -> None:
        if self.cache_file is None or not self.cache_file.is_file():
            return
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("version") == CACHE_VERSION:
            self._entries = data.get("files", {})

    def _save_cache(self) -> None:
        if self.cache_file is None:
            return
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": CACHE_VERSION, "files": self._entries}), encoding="utf-8")
            os.replace(tmp, self.cache_file)
        except OSError:
            pass  # a cache that can't be written only costs a rescan

    # Scanning ------------------------------------------------------------------
    def faces(self) -> list[FontFace]:
        """All faces, scanning the first time."""
        if not self._scanned:
            self.scan()
        return self._faces

    def changed(self) -> bool:
        """True when a folder's contents changed since the last scan."""
        if not self._scanned:
            return True
        for folder, signature in self._dir_times.items():
            try:
                if _folder_signature(folder) != signature:
                    return True
            except OSError:
                return True
        # A font folder that didn't exist at the last scan may exist now.
        return any(d.is_dir() and str(d) not in self._dir_times for d in self.dirs)

    def refresh(self) -> bool:
        """Scans again if a folder changed; returns True when it did."""
        if self.changed():
            self.scan()
            return True
        return False

    def scan(self) -> None:
        files, self._dir_times = walk_font_files(self.dirs)
        files += [f for f in self.extra_files if f.is_file()]
        if self.list_files is not None:
            files += self.list_files()
        seen: dict[str, None] = {}
        for f in files:
            seen.setdefault(str(f), None)
        dirty = False
        entries: dict[str, dict] = {}
        for path in seen:
            try:
                st = os.stat(path)
            except OSError:
                continue
            old = self._entries.get(path)
            if old and old.get("mtime") == st.st_mtime and old.get("size") == st.st_size:
                entries[path] = old
                continue
            dirty = True
            try:
                faces = [asdict(face) for face in read_faces(pathlib.Path(path))]
                entries[path] = {"mtime": st.st_mtime, "size": st.st_size, "faces": faces}
            except Exception as exc:  # not a font, or a damaged one
                entries[path] = {"mtime": st.st_mtime, "size": st.st_size, "error": str(exc)[:200]}
        if set(entries) != set(self._entries):
            dirty = True
        self._entries = entries
        self._faces = [FontFace(**face) for entry in entries.values() for face in entry.get("faces", ())]
        self._scanned = True
        if dirty:
            self._save_cache()

    # Lookup --------------------------------------------------------------------
    def families(self) -> dict[str, list[FontFace]]:
        """Faces by family name, as the files name them."""
        out: dict[str, list[FontFace]] = {}
        for face in self.faces():
            out.setdefault(face.family, []).append(face)
        return out

    def find(self, name: str) -> tuple[Optional[str], list[FontFace]]:
        """
        Returns ("family", faces) when 'name' names a family, ("face", [face]) when it
        names one face by its full or PostScript name, or (None, []). Case, spaces,
        hyphens and underscores are ignored.
        """
        key = normalize(name)
        by_family: dict[str, list[FontFace]] = {}
        for face in self.faces():
            by_family.setdefault(normalize(face.family), []).append(face)
        if key in by_family:
            return "family", by_family[key]
        for face in self.faces():
            if key in (normalize(face.full_name), normalize(face.ps_name)):
                return "face", [face]
        return None, []


_SYSTEM: Optional[FontCatalog] = None


def system_catalog() -> FontCatalog:
    """The catalog of this computer's fonts, cached on disk between runs."""
    global _SYSTEM
    if _SYSTEM is None:
        from platformdirs import user_cache_dir

        cache = pathlib.Path(user_cache_dir("ymprint")) / "fonts" / "system-fonts.json"
        _SYSTEM = FontCatalog(system_font_dirs(), cache_file=cache, list_files=registered_font_files)
    return _SYSTEM


def reset_system_catalog() -> None:
    """Forgets the system catalog (for tests, or after YMPRINT_FONT_DIRS changes)."""
    global _SYSTEM
    _SYSTEM = None
