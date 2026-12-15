"""
Making fonts ReportLab can embed, with fontTools.

ReportLab embeds TrueType outlines from static fonts. Two kinds of font are
converted first, once, and the result kept in ymprint's cache folder:

- a face of a variable font, at a given weight (and italic): an instance, so
  a family with only a variable font still has real bold and italic faces;
- a font with PostScript (CFF) outlines: its curves converted to TrueType.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
from typing import Optional

from .catalog import FontFace

# Bumped when the conversion changes, so old converted files aren't reused.
CONVERT_VERSION = 2


def cache_dir() -> pathlib.Path:
    override = os.environ.get("YMPRINT_FONT_CACHE")
    if override:
        return pathlib.Path(override)
    from platformdirs import user_cache_dir

    return pathlib.Path(user_cache_dir("ymprint")) / "fonts" / "converted"


def embeddable_file(face: FontFace, location: Optional[dict] = None) -> tuple[str, int]:
    """
    Returns (path, index) of a file ReportLab can embed for 'face': the font's own
    file when it is static TrueType, otherwise a converted copy. 'location' picks
    a variable font's instance, such as {"wght": 700}; it defaults to the font's
    default instance.
    """
    if face.outlines == "truetype" and not face.variable:
        return face.path, face.index
    location = dict(location or {})
    st = os.stat(face.path)
    key = "|".join([
        str(CONVERT_VERSION), face.path, str(face.index), str(st.st_mtime), str(st.st_size),
        ",".join(f"{k}={v}" for k, v in sorted(location.items())),
    ])
    digest = hashlib.sha1(key.encode()).hexdigest()[:16]
    stem = "".join(ch for ch in face.ps_name if ch.isalnum() or ch in "-_")[:40] or "font"
    target = cache_dir() / f"{stem}-{digest}.ttf"
    if not target.is_file():
        _convert(face, location, target)
    return str(target), 0


def _convert(face: FontFace, location: dict, target: pathlib.Path) -> None:
    from fontTools.ttLib import TTFont

    font = TTFont(face.path, fontNumber=face.index)
    try:
        if face.variable:
            from fontTools.varLib.instancer import instantiateVariableFont

            # Pin every axis: those not given at their default.
            axes = {tag: location.get(tag, default) for tag, (lo, default, hi) in face.axes.items()}
            axes = {tag: min(max(value, face.axes[tag][0]), face.axes[tag][2]) for tag, value in axes.items()}
            font = instantiateVariableFont(font, axes, updateFontNames=False)
            _rename_instance(font, face, axes)
        if "CFF " in font:
            otf_to_ttf(font)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        font.save(str(tmp))
        os.replace(tmp, target)
    finally:
        font.close()


def _rename_instance(font, face: FontFace, axes: dict) -> None:
    """
    Gives an instance its own PostScript name (Flex-Bold, Flex-W300Italic), so a
    PDF, and ReportLab, can tell the instances of one variable font apart.
    """
    weight = int(round(axes.get("wght", face.weight)))
    style = {400: "Regular", 700: "Bold"}.get(weight, f"W{weight}")
    if axes.get("ital") or face.italic:
        style = "Italic" if style == "Regular" else style + "Italic"
    base = "".join(ch for ch in face.family if ch.isalnum()) or "Font"
    ps_name = f"{base}-{style}"
    name = font["name"]
    for record in list(name.names):
        if record.nameID == 6:
            name.setName(ps_name, 6, record.platformID, record.platEncID, record.langID)
    if not any(r.nameID == 6 for r in name.names):
        name.setName(ps_name, 6, 3, 1, 0x409)


def otf_to_ttf(font, max_err: float = 1.0) -> None:
    """
    Converts 'font', a fontTools TTFont with PostScript (CFF) outlines, to TrueType
    outlines in place. After fontTools' own Snippets/otf2ttf.py.
    """
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import newTable

    glyph_order = font.getGlyphOrder()
    glyph_set = font.getGlyphSet()
    glyphs = {}
    for name in glyph_order:
        pen = TTGlyphPen(glyph_set)
        glyph_set[name].draw(Cu2QuPen(pen, max_err, reverse_direction=True))
        glyphs[name] = pen.glyph()

    font["loca"] = newTable("loca")
    font["glyf"] = glyf = newTable("glyf")
    glyf.glyphOrder = glyph_order
    glyf.glyphs = glyphs
    del font["CFF "]
    if "VORG" in font:
        del font["VORG"]
    glyf.compile(font)
    hmtx = font["hmtx"]
    for name, glyph in glyf.glyphs.items():
        if hasattr(glyph, "xMin"):
            hmtx[name] = (hmtx[name][0], glyph.xMin)

    font["maxp"] = maxp = newTable("maxp")
    maxp.tableVersion = 0x00010000
    maxp.maxZones = 1
    maxp.maxTwilightPoints = 0
    maxp.maxStorage = 0
    maxp.maxFunctionDefs = 0
    maxp.maxInstructionDefs = 0
    maxp.maxStackElements = 0
    maxp.maxSizeOfInstructions = 0
    maxp.maxComponentElements = max(
        (len(getattr(g, "components", None) or ()) for g in glyphs.values()), default=0
    )
    maxp.compile(font)

    post = font["post"]
    post.formatType = 2.0
    post.extraNames = []
    post.mapping = {}
    post.glyphOrder = glyph_order
    try:
        post.compile(font)
    except OverflowError:
        post.formatType = 3.0
    font.sfntVersion = "\000\001\000\000"
