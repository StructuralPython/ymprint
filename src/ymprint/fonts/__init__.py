"""
Fonts by name: the project's own, ymprint's bundled ones, the standard PDF fonts
and this computer's fonts, registered with ReportLab when a document names them.

Every font a document names (in `_style`, `_tablestyle`, or `<font name="…">` in
its text) is looked up in this order, and the first match is used:

1. the project's fonts: the `fonts/` folder at the project root, and the
   folders `_style: fonts: dirs:` lists;
2. the families bundled with ymprint;
3. the standard PDF fonts (Helvetica, Times, Courier), and any font a plugin
   registered with ReportLab itself;
4. the fonts installed on this computer.

A family is registered under the name the document wrote, with its faces as
`<name>-Bold`, `<name>-Italic` and `<name>-BoldItalic`, so **bold** and *italic*
markup work. A font found nowhere is drawn in the fallback font (DejaVuSans),
with a warning, or stops the render when `_style: fonts: strict: true` is set
(or the YMPRINT_STRICT_FONTS environment variable).

Plugins that choose fonts themselves can call ensure_font().
"""
from __future__ import annotations

import difflib
import os
import pathlib
import re
import warnings
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from ..errors import YmprintAuthoringError
from .catalog import FontCatalog, FontFace, normalize, system_catalog
from .convert import embeddable_file

__all__ = [
    "FontWarning", "FontNotFoundError", "FontResolver", "ensure_font",
    "font_names_in_styles", "font_names_in_text", "DEFAULT_FALLBACK",
]

DEFAULT_FALLBACK = "DejaVuSans"
FACES = ("regular", "bold", "italic", "bolditalic")
FACE_SUFFIXES = {
    "regular": "regular", "bold": "bold", "italic": "italic", "oblique": "italic",
    "bolditalic": "bolditalic", "boldoblique": "bolditalic",
}
STANDARD_FAMILIES = {"times": "Times-Roman", "helvetica": "Helvetica", "courier": "Courier",
                     "symbol": "Symbol", "zapfdingbats": "ZapfDingbats"}

# `<font name="…">` / `<font face="…">` in a document's text.
FONT_TAG = re.compile(r"""<font\b[^>]*?\b(?:name|face)\s*=\s*(["'])(.*?)\1""", re.IGNORECASE)


class FontWarning(UserWarning):
    """A font a document named was drawn in the fallback font."""


class FontNotFoundError(YmprintAuthoringError):
    """A font a document named can't be used, and fonts are strict."""


# What each font name ymprint registered points at, so a name is registered
# again only when it should now point somewhere else (a long-running daemon can
# render documents from projects that bring different fonts under one name).
_SOURCES: dict[str, tuple] = {}


def face_names(name: str) -> dict[str, str]:
    """The names a family's faces are registered under."""
    return {"regular": name, "bold": f"{name}-Bold", "italic": f"{name}-Italic",
            "bolditalic": f"{name}-BoldItalic"}


def register_ttf(name: str, path: str, index: int = 0) -> None:
    """Registers the TrueType font at 'path' (face 'index' of a collection) as 'name'."""
    key = ("file", str(path), index)
    if _SOURCES.get(name) == key and name in pdfmetrics.getRegisteredFontNames():
        return
    font = TTFont(name, str(path), subfontIndex=index)
    # ReportLab keeps the first font registered under a name, and gives a new name
    # the font already registered with the same PostScript name. Both are right for
    # the same file, and wrong for a different one: forget those entries first.
    pdfmetrics._fonts.pop(name, None)
    same_face = pdfmetrics._dynFaceNames.get(font.face.name)
    if same_face is not None and (
        getattr(same_face.face, "filename", None) != font.face.filename
        or getattr(same_face.face, "subfontIndex", 0) != index
    ):
        del pdfmetrics._dynFaceNames[font.face.name]
    pdfmetrics.registerFont(font)
    _SOURCES[name] = key


def register_family(name: str, files: dict[str, tuple[str, int]]) -> None:
    """
    Registers a family under 'name' from 'files', {face: (path, index)} for the
    faces in FACES. A missing face is drawn with the nearest one there is.
    """
    regular = files["regular"]
    bold = files.get("bold") or regular
    italic = files.get("italic") or regular
    bold_italic = files.get("bolditalic") or (files.get("bold") and bold) or italic
    names = face_names(name)
    for face, (path, index) in zip(FACES, (regular, bold, italic, bold_italic)):
        register_ttf(names[face], path, index)
    pdfmetrics.registerFontFamily(
        name, normal=names["regular"], bold=names["bold"],
        italic=names["italic"], boldItalic=names["bolditalic"],
    )


def register_standard_alias(name: str, standard: str) -> None:
    """Registers 'name' as a family drawn with the standard PDF family 'standard'."""
    from reportlab.lib.fonts import tt2ps

    names = face_names(name)
    for face, (b, i) in zip(FACES, ((0, 0), (1, 0), (0, 1), (1, 1))):
        target = tt2ps(standard, b, i)
        key = ("standard", target)
        if _SOURCES.get(names[face]) != key:
            pdfmetrics.registerFont(pdfmetrics.Font(names[face], target, "WinAnsiEncoding"))
            _SOURCES[names[face]] = key
    pdfmetrics.registerFontFamily(
        name, normal=names["regular"], bold=names["bold"],
        italic=names["italic"], boldItalic=names["bolditalic"],
    )


def known_to_reportlab(name: str) -> bool:
    """True for a standard PDF font, or a font something other than ymprint registered."""
    if name in _SOURCES:
        return False
    if name in pdfmetrics.standardFonts or name.lower() in STANDARD_FAMILIES:
        return True
    try:
        pdfmetrics.getFont(name)
        return True
    except Exception:
        return False


# --- Bundled families --------------------------------------------------------------

_BUNDLED: Optional[dict] = None


def bundled_families() -> dict[str, dict[str, tuple[str, int]]]:
    """ymprint's bundled families: {family: {face: (path, 0)}}."""
    global _BUNDLED
    if _BUNDLED is None:
        _BUNDLED = _read_bundled()
    return _BUNDLED


def _read_bundled() -> dict[str, dict[str, tuple[str, int]]]:
    from ..config.font_registry import _FONTS_DIR

    out = {}
    for folder in sorted(p for p in _FONTS_DIR.iterdir() if p.is_dir()):
        fam = folder.name
        candidates = {
            "regular": [f"{fam}.ttf"],
            "bold": [f"{fam}-Bold.ttf"],
            "italic": [f"{fam}-Italic.ttf", f"{fam}-Oblique.ttf"],
            "bolditalic": [f"{fam}-BoldItalic.ttf", f"{fam}-BoldOblique.ttf"],
        }
        faces = {}
        for face, names in candidates.items():
            for n in names:
                if (folder / n).is_file():
                    faces[face] = (str(folder / n), 0)
                    break
        if "regular" in faces:
            out[fam] = faces
    return out


# --- Picking faces -----------------------------------------------------------------

@dataclass
class Found:
    """A font found by name: its faces' files, or a standard/registered font, or why not."""
    label: str                       # where it was found: project, bundled, ...
    files: Optional[dict] = None     # {face: (path, index)}, to register
    reportlab: bool = False          # a font ReportLab already has
    problem: Optional[str] = None    # found, but can't be used


def _pick(faces: list[FontFace], bold: bool, italic: bool) -> Optional[tuple[FontFace, dict]]:
    """The face of 'faces' nearest to the weight and slant asked for, and a variable font's location."""
    target = 700 if bold else 400
    statics = [f for f in faces if f.usable and not f.variable and f.italic == italic and f.bold == bold]
    if statics:
        return min(statics, key=lambda f: (abs(f.weight - target), f.outlines != "truetype")), {}
    for f in faces:
        if not (f.usable and f.variable):
            continue
        location = {}
        if "wght" in f.axes:
            lo, _, hi = f.axes["wght"]
            location["wght"] = min(max(target, lo), hi)
        elif bold != f.bold:
            continue
        if "ital" in f.axes:
            location["ital"] = 1 if italic else 0
        elif italic != f.italic:
            continue
        return f, location
    return None


def faces_to_files(faces: list[FontFace]) -> tuple[Optional[dict], Optional[str]]:
    """
    Returns ({face: (path, index)}, None) for a family's faces, converting those
    ReportLab can't embed as they are, or (None, why) when none can be used.
    """
    usable = [f for f in faces if f.usable]
    if not usable:
        return None, faces[0].problem() if faces else "it has no faces"
    files: dict[str, tuple[str, int]] = {}
    for face, (bold, italic) in zip(FACES, ((False, False), (True, False), (False, True), (True, True))):
        picked = _pick(usable, bold, italic)
        if picked is None:
            continue
        try:
            files[face] = embeddable_file(*picked)
        except Exception as exc:
            if face == "regular":
                return None, f"converting it failed ({exc})"
    if "regular" not in files:
        # A family with only bold or italic faces: its first face is the regular one.
        try:
            files["regular"] = embeddable_file(usable[0], {})
        except Exception as exc:
            return None, f"converting it failed ({exc})"
    return files, None


def _split_face(name: str) -> Optional[tuple[str, str]]:
    """'Arial-Bold' -> ('Arial', 'bold'); None when 'name' has no face suffix."""
    base, sep, suffix = name.rpartition("-")
    if sep and base and normalize(suffix) in FACE_SUFFIXES:
        return base, FACE_SUFFIXES[normalize(suffix)]
    return None


# --- The resolver ------------------------------------------------------------------

_PROJECT_CATALOGS: dict[tuple, FontCatalog] = {}


def project_catalog(dirs: Iterable[pathlib.Path]) -> FontCatalog:
    """The catalog of a project's font folders, kept between renders (in a daemon)."""
    key = tuple(str(d) for d in dirs)
    catalog = _PROJECT_CATALOGS.get(key)
    if catalog is None:
        catalog = _PROJECT_CATALOGS[key] = FontCatalog([pathlib.Path(d) for d in key])
    else:
        catalog.refresh()
    return catalog


class FontResolver:
    """
    Finds and registers the fonts one render names. 'project_dirs' are the
    project's font folders; 'fallback', 'substitute' and 'strict' come from
    `_style: fonts:`. Warnings go on 'event' (a RenderEvent), when there is one.
    """

    def __init__(self, project_dirs: Iterable[pathlib.Path] = (), fallback: str = DEFAULT_FALLBACK,
                 substitute: Optional[dict] = None, strict: bool = False, event: Any = None):
        self.project_dirs = [pathlib.Path(d) for d in project_dirs]
        self.fallback = fallback or DEFAULT_FALLBACK
        self.substitute = {normalize(k): v for k, v in (substitute or {}).items()}
        self.strict = strict or os.environ.get("YMPRINT_STRICT_FONTS", "") not in ("", "0")
        self.event = event
        self.resolved: dict[str, str] = {}  # name -> where it was found
        self._project: Optional[FontCatalog] = None

    @classmethod
    def for_render(cls, event: Any, project_root: pathlib.Path, settings: Any) -> "FontResolver":
        root = pathlib.Path(project_root)
        dirs = [root / "fonts"] + [root / d for d in (getattr(settings, "dirs", None) or [])]
        return cls(
            dirs,
            fallback=getattr(settings, "fallback", DEFAULT_FALLBACK),
            substitute=getattr(settings, "substitute", None),
            strict=getattr(settings, "strict", False),
            event=event,
        )

    @property
    def project(self) -> FontCatalog:
        if self._project is None:
            dirs = [d for d in self.project_dirs if d.is_dir()]
            self._project = project_catalog(dirs)
        return self._project

    # Lookup -----------------------------------------------------------------------
    def find(self, name: str) -> Optional[Found]:
        """
        Where 'name' is, in the lookup order; None when it is nowhere. Each place is
        asked for the whole name, then for a family and face ('Arial-Bold'), before
        the next place is asked, so a bundled face never starts a system scan.
        """
        split = _split_face(name)
        for place in (self._in_project, self._in_bundled, self._in_reportlab, self._in_system):
            found = place(name)
            if found is None and split:
                base, face = split
                found = place(base)
                if found is not None and found.files:
                    file = found.files.get(face) or found.files["regular"]
                    found = Found(found.label, files={"regular": file})
            if found is not None:
                return found
        return None

    def _in_project(self, name: str) -> Optional[Found]:
        kind, faces = self.project.find(name)
        return self._found("project fonts", faces) if kind else None

    @staticmethod
    def _in_bundled(name: str) -> Optional[Found]:
        for fam, files in bundled_families().items():
            if normalize(fam) == normalize(name):
                return Found("bundled with ymprint", files=files)
        return None

    @staticmethod
    def _in_reportlab(name: str) -> Optional[Found]:
        return Found("a standard PDF font", reportlab=True) if known_to_reportlab(name) else None

    def _in_system(self, name: str) -> Optional[Found]:
        system = system_catalog()
        kind, faces = system.find(name)
        if not kind and system.refresh():
            kind, faces = system.find(name)
        return self._found("installed on this computer", faces) if kind else None

    @staticmethod
    def _found(label: str, faces: list[FontFace]) -> Found:
        files, problem = faces_to_files(faces)
        return Found(label, files=files, problem=problem)

    # Registration -----------------------------------------------------------------
    def ensure(self, name: str, where: str = "") -> str:
        """
        Makes 'name' usable in this render: registers it from where it is found,
        or as an alias of the fallback font. Returns where it was found.
        """
        if not isinstance(name, str) or not name.strip():
            return ""
        if name in self.resolved:
            return self.resolved[name]
        substitute = self.substitute.get(normalize(name))
        if substitute and normalize(substitute) != normalize(name):
            found = self.find(substitute)
            if found is not None and not found.problem:
                self._register(name, found)
                self.resolved[name] = f"substituted by {substitute}"
                return self.resolved[name]
            return self._fall_back(name, where, f'its substitute "{substitute}" isn\'t available either')
        found = self.find(name)
        if found is None:
            return self._fall_back(name, where, None)
        if found.problem:
            return self._fall_back(name, where, found.problem)
        self._register(name, found)
        self.resolved[name] = found.label
        return found.label

    def _register(self, name: str, found: Found) -> None:
        if found.reportlab:
            return
        register_family(name, found.files)

    def _fall_back(self, name: str, where: str, problem: Optional[str]) -> str:
        fallback = self.fallback
        found = self.find(fallback) if normalize(fallback) != normalize(name) else None
        if found is None or found.problem:
            fallback = DEFAULT_FALLBACK
            found = Found("bundled with ymprint", files=bundled_families()[DEFAULT_FALLBACK])
        at = f" ({where})" if where else ""
        if problem:
            message = f'Font "{name}"{at} can\'t be used: {problem}.'
        else:
            message = f'Font "{name}"{at} isn\'t in the project, ymprint or this computer.'
            similar = self.similar(name)
            if similar:
                message += " Did you mean " + " or ".join(f'"{s}"' for s in similar) + "?"
        if self.strict:
            query = name.split("-")[0]
            query = f'"{query}"' if " " in query else query
            raise FontNotFoundError(message + f" Run `ym fonts {query}` to see the fonts there are.")
        if found.reportlab:
            register_standard_alias(name, fallback)
        else:
            register_family(name, found.files)
        self._warn(f"{message} Drawn in {fallback}.")
        self.resolved[name] = f"fallback ({fallback})"
        return self.resolved[name]

    def similar(self, name: str) -> list[str]:
        """Up to three font family names like 'name'."""
        names = [f.family for f in self.project.faces()] + list(bundled_families())
        names += [f.family for f in system_catalog().faces()]
        by_key = {normalize(n): n for n in names}
        close = difflib.get_close_matches(normalize(name), list(by_key), n=3, cutoff=0.75)
        return [by_key[c] for c in close]

    def _warn(self, message: str) -> None:
        event = self.event
        if event is not None:
            if message in event.warnings:
                return
            event.warnings.append(message)
        if event is None or getattr(event, "mode", "api") == "api":
            warnings.warn(FontWarning(message), stacklevel=3)

    # Whole documents ----------------------------------------------------------------
    def ensure_all(self, names: Iterable[tuple[str, str]]) -> None:
        """Ensures each (name, where) pair."""
        for name, where in names:
            self.ensure(name, where)


def _walk_fonts(value: Any, path: str) -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            if isinstance(item, str) and isinstance(key, str) and key.replace("-", "_").split("_")[-1] == "font":
                yield item, here
            else:
                yield from _walk_fonts(item, here)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _walk_fonts(item, f"{path}[{i}]")


def font_names_in_styles(styles: dict, prefix: str) -> list[tuple[str, str]]:
    """The fonts a style mapping names (keys 'font', or ending in '_font'), with where."""
    return list(_walk_fonts({k: v for k, v in styles.items() if k != "fonts"}, prefix))


def font_names_in_text(value: Any, where: str) -> list[tuple[str, str]]:
    """The fonts `<font name="…">` names in the strings of 'value'."""
    found: dict[str, str] = {}

    def walk(v: Any) -> None:
        if isinstance(v, str):
            if "<font" in v or "<FONT" in v:
                for match in FONT_TAG.finditer(v):
                    found.setdefault(match.group(2), where)
        elif isinstance(v, dict):
            for k, item in v.items():
                walk(k)
                walk(item)
        elif isinstance(v, (list, tuple)):
            for item in v:
                walk(item)

    walk(value)
    return list(found.items())


def ensure_font(name: str, context: Optional[dict] = None, where: str = "") -> str:
    """
    Makes the font 'name' usable: for plugins that pick a font themselves. With
    the render 'context', the document's font settings and warnings apply.
    """
    resolver = (context or {}).get("fonts")
    if resolver is None:
        resolver = FontResolver()
    return resolver.ensure(name, where)


# Fonts ymprint's own blocks draw with: ensured on every render, so one a project
# replaced (in a long-running daemon) is put back for the next project.
INTERNAL_FONTS = ("DejaVuSans", "DejaVuSansMono")


def ensure_document_fonts(context: dict, event: Any = None) -> "FontResolver":
    """
    Registers every font the render 'context' names: in its text styles, table
    styles and `<font name>` tags in its content. Creates the render's resolver
    (context["fonts"]) the first time; later calls (after on_context hooks have
    changed the styles) reuse it.
    """
    styles = context["styles"]["ymprint"]
    resolver = context.get("fonts")
    if resolver is None:
        resolver = FontResolver.for_render(event, context["project_root"], styles.fonts)
        context["fonts"] = resolver
    names = [(name, "") for name in INTERNAL_FONTS]
    names += font_names_in_styles(styles.model_dump(by_alias=True), "_style")
    names += font_names_in_styles(context["tablestyles"]["ymprint"].model_dump(by_alias=True), "_tablestyle")
    names += font_names_in_text(context["content"], "<font> in the document")
    resolver.ensure_all(names)
    return resolver


# --- Listing (`ym fonts`) ----------------------------------------------------------

STANDARD_LISTING = {
    "Helvetica": ["Regular", "Bold", "Oblique", "Bold Oblique"],
    "Times": ["Roman", "Bold", "Italic", "Bold Italic"],
    "Courier": ["Regular", "Bold", "Oblique", "Bold Oblique"],
    "Symbol": ["Regular"],
    "ZapfDingbats": ["Regular"],
}


def _family_entry(family: str, faces: list[FontFace], source: str) -> dict:
    ordered = sorted(faces, key=lambda f: (f.italic, f.weight, f.style))
    usable = [f for f in faces if f.usable]
    problem = None if usable else (faces[0].problem() or "it can't be used")
    notes = []
    if any(f.outlines == "cff" for f in usable):
        notes.append("converted to TrueType")
    if usable and all(f.variable for f in usable):
        notes.append("bold and italic made from the variable font")
    formats = sorted({f.format_label() for f in faces})
    return {
        "family": family,
        "faces": [f.style for f in ordered],
        "source": source,
        "format": "; ".join(formats),
        "truetype": any(f.outlines == "truetype" for f in faces),
        "usable": bool(usable),
        "problem": problem,
        "notes": notes,
        "files": sorted({f.path for f in faces}),
    }


def list_fonts(query: Optional[str] = None, project_dirs: Iterable[pathlib.Path] = (),
               include_unusable: bool = False) -> tuple[list[dict], list[str]]:
    """
    Returns (families, suggestions): the font families ymprint can find, in its
    lookup order, whose names contain 'query' (ignoring case, spaces, hyphens and
    underscores), and when none do, up to five similar names.
    """
    entries: list[dict] = []
    seen: set[str] = set()

    def add(entry: dict) -> None:
        key = normalize(entry["family"])
        if key in seen:
            return  # found earlier in the lookup order: that one is used
        seen.add(key)
        entries.append(entry)

    dirs = [pathlib.Path(d) for d in project_dirs if pathlib.Path(d).is_dir()]
    if dirs:
        for family, faces in sorted(project_catalog(dirs).families().items()):
            add(_family_entry(family, faces, "project"))
    for family, files in bundled_families().items():
        labels = {"regular": "Regular", "bold": "Bold", "italic": "Italic", "bolditalic": "Bold Italic"}
        faces = [labels[k] for k in FACES if k in files]
        add({"family": family, "faces": faces, "source": "bundled", "format": "TrueType .ttf",
             "truetype": True, "usable": True, "problem": None, "notes": [],
             "files": sorted({p for p, _ in files.values()})})
    for family, faces in STANDARD_LISTING.items():
        add({"family": family, "faces": faces, "source": "PDF standard", "format": "PDF standard (Type 1)",
             "truetype": False, "usable": True, "problem": None,
             "notes": ["Western European characters only"], "files": []})
    for family, faces in sorted(system_catalog().families().items()):
        add(_family_entry(family, faces, "system"))

    if not include_unusable:
        entries = [e for e in entries if e["usable"]]
    if not query:
        return entries, []
    key = normalize(query)
    matches = [e for e in entries if key in normalize(e["family"])]
    if matches:
        return matches, []
    by_key = {normalize(e["family"]): e["family"] for e in entries}
    close = difflib.get_close_matches(key, list(by_key), n=5, cutoff=0.6)
    return [], [by_key[c] for c in close]


# --- Font names for editors (the schema) -------------------------------------------

def project_font_dirs(app: Any, start: pathlib.Path) -> list[pathlib.Path]:
    """
    The font folders of the project at or above 'start': its `fonts/` folder and
    those its config's `_style: fonts: dirs:` lists (relative to the project root).
    """
    from ..config.config_loaders import load_report_config

    root = app.project_root(pathlib.Path(start))
    dirs = [root / "fonts"]
    try:
        style, _, _ = load_report_config({}, list(app.config_layers(pathlib.Path(start))))
        dirs += [root / d for d in (style.get("_style", {}).get("fonts") or {}).get("dirs") or []]
    except Exception:
        pass  # a broken config still has its fonts/ folder
    return dirs


def schema_font_names(project_dirs: Iterable[pathlib.Path] = ()) -> list[str]:
    """
    The font names an editor can suggest that are the same on every computer: the
    project's font families, ymprint's bundled families and their faces, and the
    standard PDF fonts. Fonts installed on one computer are left out, so a schema
    file kept with a project doesn't depend on who wrote it.
    """
    names: dict[str, None] = {}
    dirs = [pathlib.Path(d) for d in project_dirs if pathlib.Path(d).is_dir()]
    if dirs:
        for family in sorted(project_catalog(dirs).families()):
            names.setdefault(family, None)
    bundled = bundled_families()
    for family in bundled:
        names.setdefault(family, None)
    for family, files in bundled.items():
        for face in FACES[1:]:
            if face in files:
                names.setdefault(pathlib.Path(files[face][0]).stem, None)
    names.setdefault("Times", None)
    for name in pdfmetrics.standardFonts:
        names.setdefault(name, None)
    return list(names)
