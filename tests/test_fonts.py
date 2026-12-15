"""Fonts by name: project, bundled, standard and system fonts, conversions and fallback."""
import json
import os
import pathlib
import textwrap
import warnings

import pymupdf
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from reportlab.pdfbase import pdfmetrics
from typer.testing import CliRunner

from ymprint import Ymprint
from ymprint.fonts import FontNotFoundError, FontWarning, catalog as font_catalog

CHARS = [chr(c) for c in range(32, 127)]


def make_font(path: pathlib.Path, family: str, style: str = "Regular", *, weight: int = 400,
              italic: bool = False, cff: bool = False, fs_type: int = 0, variable: bool = False,
              ps_name: str | None = None) -> pathlib.Path:
    """Writes a small font: a box for each printable ASCII character."""
    names = [".notdef"] + [f"g{ord(c)}" for c in CHARS]
    cmap = {ord(c): f"g{ord(c)}" for c in CHARS}
    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap(cmap)
    width = 500 + (weight - 400) // 4
    ps_name = ps_name or f"{family}-{style}".replace(" ", "")
    if cff:
        charstrings = {}
        for n in names:
            pen = T2CharStringPen(width, None)
            if n not in (".notdef", "g32"):
                pen.moveTo((50, 0)); pen.lineTo((50, 700)); pen.lineTo((width - 50, 700))
                pen.lineTo((width - 50, 0)); pen.closePath()
            charstrings[n] = pen.getCharString()
        fb.setupCFF(ps_name, {"FullName": f"{family} {style}"}, charstrings, {})
    else:
        glyphs = {}
        for n in names:
            pen = TTGlyphPen(None)
            if n not in (".notdef", "g32"):
                pen.moveTo((50, 0)); pen.lineTo((50, 700)); pen.lineTo((width - 50, 700))
                pen.lineTo((width - 50, 0)); pen.closePath()
            glyphs[n] = pen.glyph()
        fb.setupGlyf(glyphs)
    metrics = {n: (width, 50) for n in names}
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": style, "fullName": f"{family} {style}",
                       "psName": ps_name})
    selection = (0x01 if italic else 0) | (0x20 if weight >= 700 else 0) | (0x40 if style == "Regular" else 0)
    fb.setupOS2(usWeightClass=weight, fsSelection=selection, fsType=fs_type,
                sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    fb.font["head"].macStyle = (1 if weight >= 700 else 0) | (2 if italic else 0)
    if variable:
        fb.setupFvar([("wght", 100, 400, 900, "Weight")], [])
        # Heavier: every box grows 200 units wider at wght 900 (four points, then phantoms).
        variations = {}
        for n in names:
            points = 4 if n not in (".notdef", "g32") else 0
            deltas = [(0, 0), (0, 0), (200, 0), (200, 0)][:points] + [(0, 0), (200, 0), (0, 0), (0, 0)]
            variations[n] = [TupleVariation({"wght": (0, 1.0, 1.0)}, deltas)]
        fb.setupGvar(variations)
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


def make_family(folder: pathlib.Path, family: str, **kw) -> None:
    stem = family.replace(" ", "")
    make_font(folder / f"{stem}-Regular.ttf", family, "Regular", **kw)
    make_font(folder / f"{stem}-Bold.ttf", family, "Bold", weight=700, **kw)
    make_font(folder / f"{stem}-Italic.ttf", family, "Italic", italic=True, **kw)
    make_font(folder / f"{stem}-BoldItalic.ttf", family, "Bold Italic", weight=700, italic=True, **kw)


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def render(source: pathlib.Path, **kw):
    out = source.with_suffix(".pdf")
    event = Ymprint().render(source, out, mode="convert", **kw)
    return event, out


def pdf_fonts(pdf: pathlib.Path) -> set[str]:
    """The fonts a PDF uses, without the subset prefix (ABCDEF+)."""
    doc = pymupdf.open(pdf)
    return {f[3].split("+")[-1] for page in doc for f in page.get_fonts()}


@pytest.fixture
def system(no_system_fonts):
    return no_system_fonts


# --- Finding fonts ----------------------------------------------------------------


def test_a_system_family_is_found_by_name_with_its_faces(tmp_path, system):
    make_family(system, "Test Sans")
    doc = write(tmp_path / "doc.yml", """\
        _style:
          body: {font: test sans}
        Report:
          - Plain, **bold**, *italic* and ***both***.
        """)
    event, pdf = render(doc)
    assert event.warnings == []
    assert {"TestSans-Regular", "TestSans-Bold", "TestSans-Italic", "TestSans-BoldItalic"} <= pdf_fonts(pdf)


def test_a_face_is_found_by_suffix_or_full_name(tmp_path, system):
    make_family(system, "Test Sans")
    make_font(system / "TestSans-Light.ttf", "Test Sans", "Light", weight=300)
    doc = write(tmp_path / "doc.yml", """\
        Report:
          - <font name="Test Sans-Bold">suffix</font> and <font name="Test Sans Light">full name</font>.
        """)
    event, pdf = render(doc)
    assert event.warnings == []
    assert {"TestSans-Bold", "TestSans-Light"} <= pdf_fonts(pdf)


def test_the_regular_face_is_the_one_nearest_400(tmp_path, system):
    make_font(system / "a.ttf", "Weights", "Light", weight=300)
    make_font(system / "b.ttf", "Weights", "Regular", weight=400)
    make_font(system / "c.ttf", "Weights", "Medium", weight=500)
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Weights}\nReport:\n  - Text.\n")
    _, pdf = render(doc)
    assert "Weights-Regular" in pdf_fonts(pdf)


def test_project_fonts_come_before_system_fonts(tmp_path, system):
    make_font(system / "sys.ttf", "House", ps_name="House-System")
    project = tmp_path / "proj"
    write(project / "p.ymprint.yml", "_doc: {}\n")
    make_font(project / "fonts" / "house.ttf", "House", ps_name="House-Project")
    doc = write(project / "docs" / "doc.yml", "_style:\n  body: {font: House}\nReport:\n  - Text.\n")
    _, pdf = render(doc)
    assert "House-Project" in pdf_fonts(pdf)


def test_the_folders_style_fonts_dirs_lists_are_project_fonts(tmp_path):
    project = tmp_path / "proj"
    write(project / "p.ymprint.yml", "_style:\n  fonts:\n    dirs: [brand/type]\n")
    make_font(project / "brand" / "type" / "corp.ttf", "Corporate")
    doc = write(project / "doc.yml", "_style:\n  body: {font: Corporate}\nReport:\n  - Text.\n")
    event, pdf = render(doc)
    assert event.warnings == []
    assert "Corporate-Regular" in pdf_fonts(pdf)


def test_a_project_font_replaces_a_bundled_one_only_in_its_project(tmp_path):
    project = tmp_path / "proj"
    write(project / "p.ymprint.yml", "_doc: {}\n")
    make_font(project / "fonts" / "inter.ttf", "Inter", ps_name="Inter-Project")
    ours = write(project / "doc.yml", "_style:\n  body: {font: Inter}\nReport:\n  - Text.\n")
    other = write(tmp_path / "elsewhere" / "doc.yml", "_style:\n  body: {font: Inter}\nReport:\n  - Text.\n")

    _, pdf = render(ours)
    assert "Inter-Project" in pdf_fonts(pdf)
    # The same process (a daemon) renders another project's document: bundled Inter again.
    _, pdf = render(other)
    assert "Inter-Project" not in pdf_fonts(pdf)
    assert pdfmetrics.getFont("Inter").face.filename.endswith(os.path.join("Inter", "Inter.ttf"))


def test_standard_and_bundled_fonts_never_scan_the_system(tmp_path, monkeypatch):
    scans = []
    monkeypatch.setattr(font_catalog.FontCatalog, "scan", lambda self: scans.append(self))
    doc = write(tmp_path / "doc.yml", """\
        _style:
          body: {font: Times}
          headings: {font: Inter-Bold}
        Report:
          - <font name="Courier">code</font> and <font name="DejaVuSerif">serif</font>.
        """)
    event, _ = render(doc)
    assert event.warnings == []
    assert [s for s in scans if s is font_catalog.system_catalog()] == []


# --- Every place a font is named --------------------------------------------------


def test_table_styles_named_styles_and_partials_name_fonts_too(tmp_path, system):
    make_family(system, "Table Face")
    make_font(system / "s.ttf", "Styled", ps_name="Styled-Regular")
    make_font(system / "p.ttf", "Partial Face", ps_name="PartialFace-Regular")
    write(tmp_path / "part.yml", 'Part:\n  - <font name="Partial Face">from a partial</font>\n')
    doc = write(tmp_path / "doc.yml", """\
        _tablestyle:
          headers:
            text: {font: Table Face}
          body:
            text: {font: Table Face}
        _style:
          styles:
            fancy:
              body: {font: Styled}
        Report:
          - _table:
              data: [{a: 1, b: 2}]
          - _textstyle: fancy
          - In a named style.
          - _include: PART
        """.replace("PART", str(tmp_path / "part.yml")))
    event, pdf = render(doc)
    assert event.warnings == []
    fonts = pdf_fonts(pdf)
    assert {"TableFace-Bold", "TableFace-Regular", "Styled-Regular", "PartialFace-Regular"} <= fonts


# --- Conversions ------------------------------------------------------------------


def test_postscript_outlines_are_converted_to_truetype(tmp_path, system):
    make_font(system / "ps.otf", "Post Script", cff=True)
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Post Script}\nReport:\n  - Text.\n")
    event, pdf = render(doc)
    assert event.warnings == []
    assert "PostScript-Regular" in pdf_fonts(pdf)
    converted = list(pathlib.Path(os.environ["YMPRINT_FONT_CACHE"]).glob("*.ttf"))
    assert len(converted) == 1 and "glyf" in TTFont(converted[0])


def test_a_variable_font_gives_real_bold(tmp_path, system):
    make_font(system / "var.ttf", "Flex", variable=True)
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Flex}\nReport:\n  - Plain and **bold**.\n")
    event, pdf = render(doc)
    assert event.warnings == []
    regular, bold = pdfmetrics.getFont("Flex"), pdfmetrics.getFont("Flex-Bold")
    assert regular.face.filename != bold.face.filename
    instance = TTFont(bold.face.filename)
    assert "fvar" not in instance
    # Boxes are 200 units wider at wght 900, so 120 wider at 700 (60% of the way from 400).
    assert instance["hmtx"]["g65"][0] == TTFont(system / "var.ttf")["hmtx"]["g65"][0] + 120


def test_converted_fonts_are_made_once(tmp_path, system, monkeypatch):
    from ymprint.fonts import convert

    make_font(system / "ps.otf", "Post Script", cff=True)
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Post Script}\nReport:\n  - Text.\n")
    render(doc)
    made = []
    monkeypatch.setattr(convert, "_convert", lambda *a: made.append(a))
    pdfmetrics._fonts.pop("Post Script", None)
    render(doc)
    assert made == []


# --- Fallback ---------------------------------------------------------------------


def test_a_missing_font_is_drawn_in_dejavusans_with_a_warning(tmp_path):
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Calibri}\nReport:\n  - Text.\n")
    with pytest.warns(FontWarning):
        event = Ymprint().render(doc, tmp_path / "out.pdf")
    assert event.warnings == [
        'Font "Calibri" (_style.body.font) isn\'t in the project, ymprint or this computer. Drawn in DejaVuSans.'
    ]
    assert "DejaVuSans" in pdf_fonts(tmp_path / "out.pdf")


def test_the_warning_comes_back_on_every_render(tmp_path):
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Calibri}\nReport:\n  - Text.\n")
    first, _ = render(doc)
    second, _ = render(doc)
    assert len(first.warnings) == len(second.warnings) == 1


def test_the_warning_suggests_a_similar_name(tmp_path, system):
    make_family(system, "Garamondo")
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Garamondoo}\nReport:\n  - Text.\n")
    event, _ = render(doc)
    assert 'Did you mean "Garamondo"?' in event.warnings[0]


def test_a_font_found_later_is_used_on_the_next_render(tmp_path, system):
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Late Font}\nReport:\n  - Text.\n")
    event, _ = render(doc)
    assert event.warnings
    make_font(system / "late.ttf", "Late Font")
    event, pdf = render(doc)
    assert event.warnings == []
    assert "LateFont-Regular" in pdf_fonts(pdf)


def test_a_font_that_forbids_embedding_falls_back(tmp_path, system):
    make_font(system / "locked.ttf", "Locked", fs_type=0x0002)
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Locked}\nReport:\n  - Text.\n")
    event, _ = render(doc)
    assert "licence doesn't allow embedding" in event.warnings[0]


def test_the_fallback_and_substitutes_can_be_set(tmp_path, system):
    make_family(system, "Carlito")
    doc = write(tmp_path / "doc.yml", """\
        _style:
          fonts:
            fallback: Times
            substitute: {Calibri: Carlito}
          body: {font: Calibri}
          headings: {font: Missing Display}
        Report:
          - Text.
        """)
    event, pdf = render(doc)
    assert event.warnings == [
        'Font "Missing Display" (_style.headings.font) isn\'t in the project, ymprint or this computer. Drawn in Times.'
    ]
    assert {"Carlito-Regular", "Times-Roman"} <= pdf_fonts(pdf)


def test_strict_fonts_stop_the_render(tmp_path):
    doc = write(tmp_path / "doc.yml", "_style:\n  fonts: {strict: true}\n  body: {font: Calibri}\nReport:\n  - Text.\n")
    with pytest.raises(FontNotFoundError, match="ym fonts Calibri"):
        Ymprint().render(doc, tmp_path / "out.pdf")


def test_convert_strict_fonts(tmp_path):
    doc = write(tmp_path / "doc.yml", "_style:\n  body: {font: Calibri}\nReport:\n  - Text.\n")
    result = CliRunner().invoke(Ymprint().cli(), ["convert", str(doc), "--strict-fonts"], terminal_width=300)
    assert result.exit_code == 1
    assert 'Font "Calibri"' in result.output


def test_the_schema_knows_the_font_settings():
    from ymprint.schema import document_schema

    fonts = document_schema(Ymprint())["properties"]["_style"]["properties"]["fonts"]
    assert set(fonts["properties"]) == {"dirs", "fallback", "substitute", "strict"}
    assert fonts["additionalProperties"] is False


def font_choices(field: dict) -> list:
    return field["anyOf"][0]["enum"]


def test_the_schema_suggests_fonts_wherever_one_is_named():
    from ymprint.schema import document_schema

    schema = document_schema(Ymprint())
    defs = schema["$defs"]
    fields = [defs[k]["properties"]["font"] for k in defs if "font" in defs[k].get("properties", {})]
    settings = schema["properties"]["_style"]["properties"]["fonts"]["properties"]
    fields += [settings["fallback"], settings["substitute"]["additionalProperties"]]
    # body, headings, bullets; table header and body text; fallback; substitute.
    assert len(fields) == 7
    for field in fields:
        names = font_choices(field)
        assert {"Inter", "Inter-Bold", "DejaVuSans", "Helvetica", "Times", "Courier-Bold"} <= set(names)
        assert {"type": "string"} in field["anyOf"]  # any other name is still allowed


def test_a_document_naming_any_font_is_still_valid():
    from jsonschema import Draft202012Validator

    from ymprint.schema import document_schema

    doc = {"_style": {"body": {"font": "Segoe UI"}, "fonts": {"substitute": {"Calibri": "Carlito"}}},
           "Report": ["Text."]}
    assert list(Draft202012Validator(document_schema(Ymprint())).iter_errors(doc)) == []


def test_a_projects_schema_file_suggests_its_own_fonts(tmp_path, system):
    from ymprint.schema import schema_file, write_schema_file

    write(tmp_path / "p.ymprint.yml", "_style:\n  fonts:\n    dirs: [brand]\n")
    make_font(tmp_path / "fonts" / "house.ttf", "House Serif")
    make_font(tmp_path / "brand" / "corp.ttf", "Corporate Sans")
    make_family(system, "Only On This Computer")
    app = Ymprint()
    write_schema_file(app, schema_file(app, tmp_path))
    schema = json.loads(schema_file(app, tmp_path).read_text())
    names = font_choices(schema["$defs"]["style.BodyTextStyle"]["properties"]["font"])
    assert names[:2] == ["Corporate Sans", "House Serif"]
    assert "Only On This Computer" not in names  # installed fonts differ from computer to computer


# --- The catalog ------------------------------------------------------------------


def test_the_catalog_reads_only_new_and_changed_files(tmp_path, monkeypatch):
    folder = tmp_path / "fonts"
    make_font(folder / "a.ttf", "Alpha")
    cache = tmp_path / "cache.json"
    font_catalog.FontCatalog([folder], cache_file=cache).scan()

    reads = []
    real = font_catalog.read_faces
    monkeypatch.setattr(font_catalog, "read_faces", lambda p: reads.append(p.name) or real(p))
    again = font_catalog.FontCatalog([folder], cache_file=cache)
    assert again.find("Alpha")[0] == "family"
    assert reads == []  # from the cache on disk
    assert again.refresh() is False

    make_font(folder / "b.ttf", "Beta")
    assert again.refresh() is True
    assert reads == ["b.ttf"]
    assert again.find("beta")[0] == "family"


def test_a_file_that_isnt_a_font_is_skipped(tmp_path):
    folder = tmp_path / "fonts"
    (folder).mkdir()
    (folder / "broken.ttf").write_bytes(b"not a font")
    make_font(folder / "ok.ttf", "Okay")
    catalog = font_catalog.FontCatalog([folder])
    assert [f.family for f in catalog.faces()] == ["Okay"]


# --- ym fonts ---------------------------------------------------------------------


def run_fonts(*args, cwd=None):
    old = os.getcwd()
    if cwd:
        os.chdir(cwd)
    try:
        return CliRunner().invoke(Ymprint().cli(), ["fonts", *args], env={"COLUMNS": "300"})
    finally:
        os.chdir(old)


def test_ym_fonts_finds_by_part_of_the_name(tmp_path, system):
    make_family(system, "Test Sans")
    make_font(system / "ps.otf", "Post Script", cff=True)
    result = run_fonts("testsa", cwd=tmp_path)
    assert result.exit_code == 0, result.output
    assert "Test Sans" in result.output and "TrueType .ttf" in result.output
    assert "Regular, Bold, Italic, Bold Italic" in result.output
    result = run_fonts("post", cwd=tmp_path)
    assert "PostScript outlines" in result.output and "converted to TrueType" in result.output


def test_ym_fonts_lists_project_bundled_and_standard_fonts_in_order(tmp_path):
    write(tmp_path / "p.ymprint.yml", "_doc: {}\n")
    make_font(tmp_path / "fonts" / "mine.ttf", "Mine")
    result = run_fonts("--json", cwd=tmp_path)
    data = json.loads(result.output)
    sources = [(f["family"], f["source"]) for f in data["fonts"]]
    assert sources[0] == ("Mine", "project")
    assert ("Inter", "bundled") in sources and ("Helvetica", "PDF standard") in sources


def test_ym_fonts_hides_unusable_fonts_unless_asked(tmp_path, system):
    make_font(system / "locked.ttf", "Locked")
    make_font(system / "locked2.ttf", "Locked Two", fs_type=0x0002)
    assert "Locked Two" not in run_fonts("locked", cwd=tmp_path).output
    result = run_fonts("locked", "--all", cwd=tmp_path)
    assert "Locked Two" in result.output and "doesn't allow embedding" in result.output


def test_ym_fonts_suggests_when_nothing_matches(tmp_path, system):
    make_family(system, "Garamondo")
    result = run_fonts("garamondi", cwd=tmp_path)
    assert result.exit_code == 1
    assert "Similar: Garamondo" in result.output


def test_the_style_schema_has_its_real_shape():
    from jsonschema import Draft202012Validator

    from ymprint.schema import document_schema

    schema = document_schema(Ymprint())
    style = schema["properties"]["_style"]
    assert {"body", "headings", "code", "styles", "fonts"} <= set(style["properties"])
    good = {"_style": {"body": {"font": "Inter", "size": 9}, "headings": {"font": "Inter-Bold"},
                       "styles": {"small": {"body": {"size": 7}}}, "fonts": {"fallback": "Times"}},
            "Report": ["Text."]}
    assert list(Draft202012Validator(schema).iter_errors(good)) == []
    bad = {"_style": {"body": {"size": "big"}}, "Report": ["Text."]}
    assert list(Draft202012Validator(schema).iter_errors(bad))
