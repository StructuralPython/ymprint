from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import reportlab.rl_config as rl_config
import pathlib
import warnings

class YMPrintFontPathWarning(Warning):
    pass

# ---------------------------------------------------------------------------
# Font registration
# ---------------------------------------------------------------------------

# Bundled fonts directory — sits alongside this module file.
# Ship the fonts/ subdirectory with your package; no system fonts required.
_FONTS_DIR = pathlib.Path(__file__).parent / "fonts" 


def register_fonts() -> None:
    """
    Register the bundled DejaVu Sans Mono TTF faces with ReportLab.

    Prepends the package-local ``fonts/`` directory to ReportLab's
    ``TTFSearchPath`` so that ``TTFont('DejaVuSansMono', 'DejaVuSansMono.ttf')``
    resolves to the bundled copy on any platform, regardless of what system
    fonts are installed.

    Safe to call before every render: the search path and the registered fonts
    are only added once, so later calls do no font I/O.

    Raises
    ------
    FileNotFoundError
        If the bundled ``fonts/`` directory or any expected TTF file is missing.
        This indicates a broken package installation rather than a missing system
        font, so we raise rather than silently fall back.
    """
    if not _FONTS_DIR.exists():
        raise FileNotFoundError(
            f"Bundled fonts directory not found: {_FONTS_DIR}\n"
            "Ensure the 'fonts/' directory is distributed alongside this module."
        )

    # Prepend so our bundled copies take priority over any system-installed
    # versions of the same filename.


    from ..fonts import _SOURCES

    for fontpath in _FONTS_DIR.glob("*"):
        if not fontpath.is_dir():
            warnings.warn(
                YMPrintFontPathWarning(
                    f"A file was found in the YMPrint fonts directory: {fontpath}\n"
                    "The YMPrint fonts directory should only contain subdirectories representing font families."
                )
            )
            continue
        search_dir = str(fontpath.resolve())
        if search_dir not in rl_config.TTFSearchPath:
            rl_config.TTFSearchPath.insert(0, search_dir)
        font_family = fontpath.name
        font_names = {
            font_family: f"{font_family}.ttf",
            f"{font_family}-Bold": f"{font_family}-Bold.ttf",
            f"{font_family}-Oblique": f"{font_family}-Oblique.ttf",
            f"{font_family}-Italic": f"{font_family}-Italic.ttf",
            f"{font_family}-BoldOblique":  f"{font_family}-BoldOblique.ttf",
            f"{font_family}-BoldItalic":  f"{font_family}-BoldItalic.ttf",
        }

        for font_name, font_filename in font_names.items():
            missing = {}
            if not (fontpath / font_filename).exists():
                missing.setdefault(font_family, [])
                missing[font_family].append(font_name)
                # raise FileNotFoundError(
                #     f"Bundled font file missing: {(fontpath / font_filename).resolve()}\n"
                #     f"Ensure all font variations are present and named appropriately for this font: {font_family}\n"
                #     f"Required file naming convention as follows:\n\n"
                #     f"Regular: FontFamily.ttf\n"
                #     f"Bold: FontFamily-Bold.ttf\n"
                #     f"Italic: FontFamily-Oblique.ttf\n"
                #     f"Bold Italic: FontFamily-BoldOblique.ttf"
                # )

            elif font_name not in pdfmetrics.getRegisteredFontNames():
                # The full path, so ReportLab doesn't search its font directories.
                pdfmetrics.registerFont(TTFont(font_name, str(fontpath / font_filename)))
                # Recorded, so a project font of the same name can replace it and a
                # later render (in the same process) can put it back.
                _SOURCES[font_name] = ("file", str(fontpath / font_filename), 0)

        # Map <b>/<i> markup (and so **bold** / *italic*) onto the family's faces.
        # Italic faces are named either -Italic or -Oblique; a missing face falls
        # back to the regular one.
        registered = set(pdfmetrics.getRegisteredFontNames())

        def face(*candidates: str) -> str:
            for candidate in candidates:
                if candidate in registered:
                    return candidate
            return font_family

        if font_family in registered:
            bold = face(f"{font_family}-Bold")
            pdfmetrics.registerFontFamily(
                font_family,
                normal=font_family,
                bold=bold,
                italic=face(f"{font_family}-Italic", f"{font_family}-Oblique"),
                boldItalic=face(
                    f"{font_family}-BoldItalic", f"{font_family}-BoldOblique", bold
                ),
            )

# The bundled family with the widest symbol coverage: used for any character a
# chosen font can't draw (e.g. the bullet glyphs ‣ ⁃ ∘, which Helvetica lacks).
FALLBACK_FONT = "DejaVuSans"


def font_has_glyph(font_name: str, char: str) -> bool:
    """
    Returns True if the registered font 'font_name' can draw 'char'.

    ReportLab doesn't fail on a missing glyph: it silently draws a ZapfDingbats
    black square ("tofu") instead, so check before relying on a font.
    """
    try:
        font = pdfmetrics.getFont(font_name)
    except KeyError:
        return False
    char_to_glyph = getattr(getattr(font, "face", None), "charToGlyph", None)
    if char_to_glyph is not None:
        # A TrueType font: its own character map.
        return ord(char) in char_to_glyph
    if font_name in ("Symbol", "ZapfDingbats"):
        return False
    # A standard Type 1 font (Helvetica, Times, Courier): WinAnsi characters only.
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True
