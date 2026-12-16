import pathlib
import textwrap

from pypdf import PdfReader

from ymprint.report_reader import load_report


def render(tmp_path: pathlib.Path, source: str) -> PdfReader:
    src = tmp_path / "deck.yml"
    src.write_text(textwrap.dedent(source))
    dest = tmp_path / "deck.pdf"
    load_report(src, dest, None)
    return PdfReader(dest)


def page_texts(reader: PdfReader) -> list[str]:
    return [page.extract_text() for page in reader.pages]


DECK = """
    _doc:
      page-size: [960, 540]
      slides: true
    First slide:
      - Alpha
    Second slide:
      - Bravo
      - Sub heading:
        - Nested content stays on its slide
    Third slide: Charlie
"""


def test_each_top_level_heading_is_one_slide(tmp_path):
    reader = render(tmp_path, DECK)
    texts = page_texts(reader)
    assert len(texts) == 3
    assert "First slide" in texts[0] and "Alpha" in texts[0]
    assert "Second slide" in texts[1] and "Nested content" in texts[1]
    assert "Third slide" in texts[2] and "Charlie" in texts[2]


def test_slide_mode_off_does_not_break_pages(tmp_path):
    reader = render(tmp_path, DECK.replace("slides: true", "slides: false"))
    assert len(reader.pages) == 1


def test_slide_mode_from_config_file(tmp_path):
    (tmp_path / "deck.ymprint.yml").write_text("_doc:\n  slides: true\n")
    src = tmp_path / "deck.yml"
    src.write_text("One:\n  - a\nTwo:\n  - b\n")
    dest = tmp_path / "deck.pdf"
    load_report(src, dest, tmp_path)
    assert len(PdfReader(dest).pages) == 2


def test_nested_headings_do_not_start_slides(tmp_path):
    reader = render(tmp_path, """
        _doc:
          slides: true
        Only slide:
          - Part one:
            - a
          - Part two:
            - b
    """)
    assert len(reader.pages) == 1


# --- Layouts and frames --------------------------------------------------------------

import pytest
from reportlab.platypus import Paragraph, Table

from ymprint.config.config_loaders import load_report_config
from ymprint.config.doctemplate import FrameConfig
from ymprint.context_builder import build_context
from ymprint.exceptions import YMPrintSyntaxException
from ymprint.slides import SlideFlowable
from ymprint.story_builder import build_story

TEST_DATA = pathlib.Path(__file__).parent / "test-data"

SLIDE_DOC = {
    "page-size": [960, 540],
    "slides": True,
    "templates": {"default": {"margins": {"top": 20, "left": 40, "right": 40, "bottom": 20}}},
}


def slide_story(content: dict, doc: dict = SLIDE_DOC, config_path=None):
    source = {"_doc": dict(doc), **content}
    styles, tbl, doc_data = load_report_config(source, config_path)
    context = build_context(
        source, styles, doc_data, tbl, {}, TEST_DATA / "deck.yml", TEST_DATA / "deck.pdf", None
    )
    return build_story(source, context)


def frame_texts(slide: SlideFlowable) -> dict[str, list[str]]:
    return {
        frame.name: [f.getPlainText() for f in frame.flowables if isinstance(f, Paragraph)]
        for frame in slide.frames
    }


def test_frame_box_resolves_fractions_and_points():
    frame = FrameConfig.model_validate([0.5, 0.25, 100, 0.5])
    # y is converted from top-left to ReportLab's bottom-left origin
    assert frame.resolve(800, 400) == (400.0, 100.0, 100.0, 200.0)


def test_frame_accepts_mapping_form():
    frame = FrameConfig.model_validate({"box": [0, 0, 1, 1], "valign": "middle", "overflow": "error"})
    assert (frame.valign, frame.overflow) == ("middle", "error")


def test_frame_accepts_named_edges():
    frame = FrameConfig.model_validate({"left": 0.5, "top": 0.25, "width": 100, "height": 0.5, "valign": "bottom"})
    assert frame.box == (0.5, 0.25, 100, 0.5) and frame.valign == "bottom"
    assert frame.resolve(800, 400) == (400.0, 100.0, 100.0, 200.0)


def test_named_edges_left_and_top_default_to_zero():
    assert FrameConfig.model_validate({"width": 1, "height": 0.4}).box == (0, 0, 1, 0.4)


@pytest.mark.parametrize("value, message", [
    ({"left": 0, "top": 0, "width": 1}, "needs a height"),
    ({"top": 0.5}, "needs a width and a height"),
    ({"box": [0, 0, 1, 1], "width": 1, "height": 1}, "not both"),
    ({"width": 0, "height": 1}, "width and height positive"),
])
def test_named_edges_are_checked(value, message):
    with pytest.raises(ValueError, match=message):
        FrameConfig.model_validate(value)


@pytest.mark.parametrize("bad_box", [[0, 0, 1], [0, 0, 0, 1], [-1, 0, 1, 1]])
def test_frame_rejects_invalid_box(bad_box):
    with pytest.raises(ValueError):
        FrameConfig.model_validate(bad_box)


def test_default_layout_puts_title_and_content_in_body():
    (slide,) = slide_story({"Hello": ["a", "b"]})
    assert isinstance(slide, SlideFlowable)
    assert frame_texts(slide) == {"body": ["Hello", "a", "b"]}


def test_frame_directive_routes_content():
    (slide,) = slide_story({
        "Side by side": [{"_slide": "two-column"}, "left text", {"_frame": "right"}, "right text"],
    })
    assert frame_texts(slide) == {
        "title": ["Side by side"],
        "left": ["left text"],
        "right": ["right text"],
    }


def test_frame_directive_in_mapping_form():
    (slide,) = slide_story({
        "Mapping slide": {"_slide": "two-column", "_frame": "right", "Sub": ["nested"]},
    })
    texts = frame_texts(slide)
    assert texts["left"] == []
    assert texts["right"] == ["Sub", "nested"]


def test_leading_textstyle_applies_to_whole_slide():
    doc_style = {"styles": {"big": {"body": {"size": 30}}}}
    source = {"_style": doc_style, "Styled": [{"_textstyle": "big"}, {"_slide": "two-column"}, "l", {"_frame": "right"}, "r"]}
    (slide,) = slide_story(source)
    sizes = {f.name: [p.style.fontSize for p in f.flowables if isinstance(p, Paragraph)] for f in slide.frames}
    assert sizes["left"] == [30] and sizes["right"] == [30]


def test_image_is_sized_to_its_frame():
    (slide,) = slide_story({
        "Picture": [{"_slide": "two-column"}, {"_frame": "right"}, {"_img": {"source": "test_image.png"}}],
    })
    right = next(f for f in slide.frames if f.name == "right")
    (table,) = right.flowables
    assert isinstance(table, Table)
    assert table._colWidths[0] <= right.width


def test_custom_layouts_merge_across_config_layers(tmp_path):
    (tmp_path / "deck.ymprint.yml").write_text(
        "_doc:\n  layouts:\n    from-config:\n      main: [0, 0, 1, 1]\n"
    )
    doc = {**SLIDE_DOC, "layouts": {"from-content": {"main": [0, 0, 1, 1]}}}
    first, *_, second = slide_story(
        {"A": [{"_slide": "from-config"}, "a"], "B": [{"_slide": "from-content"}, "b"]},
        doc=doc, config_path=tmp_path,
    )
    assert [f.name for f in first.frames] == ["main"]
    assert [f.name for f in second.frames] == ["main"]


def test_unknown_layout_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="layout 'nope' not found"):
        slide_story({"S": [{"_slide": "nope"}]})


def test_unknown_frame_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="Frame 'middle' not found"):
        slide_story({"S": [{"_frame": "middle"}, "x"]})


def test_slide_directive_must_come_first():
    with pytest.raises(YMPrintSyntaxException, match="first item"):
        slide_story({"S": ["x", {"_slide": "two-column"}]})


def test_frame_inside_a_subsection_switches_the_frame():
    (slide,) = slide_story({
        "S": [{"_slide": "two-column"}, "intro", {"Sub": ["in left", {"_frame": "right"}, "in right"]}],
    })
    assert frame_texts(slide) == {"title": ["S"], "left": ["intro", "Sub", "in left"], "right": ["in right"]}


def test_a_heading_can_sit_in_one_frame_and_its_content_in_another():
    (slide,) = slide_story({
        "S": [{"_slide": "two-column"}, {"Sub": [{"_frame": "right"}, "under Sub"]}],
    })
    assert frame_texts(slide) == {"title": ["S"], "left": ["Sub"], "right": ["under Sub"]}


def test_a_nested_frame_holds_after_its_subsection_ends():
    # `_frame` is not scoped like `_textstyle`: what follows stays in the frame.
    (slide,) = slide_story({
        "S": [{"_slide": "two-column"}, {"Sub": ["a", {"_frame": "right"}, "b"]}, "after Sub"],
    })
    assert frame_texts(slide)["right"] == ["b", "after Sub"]


def test_frame_lines_after_a_one_sentence_subsection():
    # `- Name: text` is a sub-section in YAML; the `_frame` lines after it still route.
    (slide,) = slide_story({
        "S": [{"_slide": "two-column"}, {"YMPrint": "The tour."}, {"_frame": "right"}, "Connor"],
    })
    assert frame_texts(slide) == {"title": ["S"], "left": ["YMPrint", "The tour."], "right": ["Connor"]}


def test_a_block_after_a_nested_frame_is_sized_to_that_frame():
    (slide,) = slide_story({
        "Picture": [{"_slide": "two-column"}, {"Sub": [{"_frame": "right"}, {"_img": {"source": "test_image.png", "width_ratio": 1}}]}],
    })
    right = next(f for f in slide.frames if f.name == "right")
    (table,) = right.flowables
    assert isinstance(table, Table)
    assert table._colWidths[0] == pytest.approx(right.width, rel=0.02)


def test_an_unknown_nested_frame_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="Frame 'middle' not found in layout 'two-column' on slide 'S'"):
        slide_story({"S": [{"_slide": "two-column"}, {"Sub": [{"_frame": "middle"}, "x"]}]})


def test_a_nested_slide_directive_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="first item of slide 'S'"):
        slide_story({"S": [{"Sub": [{"_slide": "two-column"}]}]})


def test_frame_outside_any_slide_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="slide's content"):
        slide_story({"_frame": "right", "S": ["x"]})


def test_a_partial_included_in_a_slide_can_switch_frames(tmp_path):
    import pymupdf

    card = tmp_path / "card.yml"
    card.write_text("- on the left\n- _frame: right\n- on the right\n")
    render(tmp_path, f"""
        _doc:
          page-size: [960, 540]
          slides: true
        Card:
          - _slide: two-column
          - _include: {{path: {card}}}
    """)
    with pymupdf.open(tmp_path / "deck.pdf") as pdf:
        page = pdf[0]
        left, right = (page.search_for(t)[0].x0 for t in ("on the left", "on the right"))
    assert left < 480 < right


def test_directives_outside_slide_mode_are_rejected():
    doc = {**SLIDE_DOC, "slides": False}
    with pytest.raises(YMPrintSyntaxException, match="slide mode"):
        slide_story({"S": [{"_frame": "right"}]}, doc=doc)


LONG_TEXT = "Lots of words in a long paragraph. " * 200


def test_overflow_shrink_keeps_slide_on_one_page(tmp_path):
    reader = render(tmp_path, f"""
        _doc:
          page-size: [960, 540]
          slides: true
        Too much:
          - "{LONG_TEXT}"
    """)
    assert len(reader.pages) == 1


def test_overflow_error_is_an_authoring_error(tmp_path):
    with pytest.raises(YMPrintSyntaxException, match="does not fit"):
        render(tmp_path, f"""
            _doc:
              page-size: [960, 540]
              slides: true
              layouts:
                strict:
                  body:
                    box: [0, 0, 1, 1]
                    overflow: error
            Too much:
              - _slide: strict
              - "{LONG_TEXT}"
        """)


# --- Per-slide page templates ------------------------------------------------------

TEMPLATED_DECK = """
    _doc:
      page-size: [960, 540]
      slides: true
      templates:
        content:
          margins: {top: 20, left: 20, right: 20, bottom: 20}
        cover:
          margins: {top: 200, left: 100, right: 100, bottom: 20}
          background:
            filepath: background.pdf
            relative-to: source
    First:
      - one
    Cover slide:
      - _slide: {template: cover}
      - two
    Back to content:
      - three
"""


def make_background(path: pathlib.Path):
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(path), pagesize=(960, 540))
    canvas.drawString(10, 10, "BACKGROUND MARK")
    canvas.showPage()
    canvas.save()


def test_slide_template_applies_to_that_slide_only(tmp_path):
    make_background(tmp_path / "background.pdf")
    texts = page_texts(render(tmp_path, TEMPLATED_DECK))
    assert len(texts) == 3
    assert "BACKGROUND MARK" not in texts[0]
    assert "BACKGROUND MARK" in texts[1] and "two" in texts[1]
    assert "BACKGROUND MARK" not in texts[2]


def test_slide_frames_use_the_slide_template_content_box():
    doc = {
        **SLIDE_DOC,
        "templates": {
            "content": {"margins": {"top": 20, "left": 20, "right": 20, "bottom": 20}},
            "narrow": {"margins": {"top": 20, "left": 200, "right": 200, "bottom": 20}},
        },
    }
    first, _, _, second = slide_story(
        {"A": ["a"], "B": [{"_slide": {"template": "narrow"}}, "b"]}, doc=doc
    )
    assert first.width == 920
    assert second.width == 560


def test_unknown_slide_template_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="not found"):
        slide_story({"A": ["a"], "B": [{"_slide": {"template": "nope"}}]})


def text_x_positions(page) -> dict[str, float]:
    """{text: x} for each piece of text drawn on a page."""
    found = {}

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            found[text.strip()] = tm[4] * cm[0] + cm[4]

    page.extract_text(visitor_text=visit)
    return found


def test_first_slide_can_open_on_another_template(tmp_path):
    # The cover template is listed second; the deck still opens on it, and a slide
    # without a template goes back to the first one listed.
    reader = render(tmp_path, """
        _doc:
          page-size: [960, 540]
          slides: true
          templates:
            content:
              margins: {top: 20, left: 40, right: 40, bottom: 20}
            cover:
              margins: {top: 20, left: 400, right: 40, bottom: 20}
        Cover slide:
          - _slide: {template: cover}
          - Alpha
        Content slide:
          - Bravo
    """)
    cover = text_x_positions(reader.pages[0])
    content = text_x_positions(reader.pages[1])
    assert cover["Alpha"] == pytest.approx(400, abs=1)
    assert content["Bravo"] == pytest.approx(40, abs=1)


def test_unknown_slide_setting_is_an_authoring_error():
    with pytest.raises(YMPrintSyntaxException, match="Unknown `_slide` setting"):
        slide_story({"A": [{"_slide": {"colour": "red"}}]})


# --- Frame content -------------------------------------------------------------------

def test_keep_together_blocks_render_inside_frames(tmp_path):
    # _code returns a KeepTogether, which has nothing to draw inside a frame
    reader = render(tmp_path, """
        _doc:
          slides: true
        Code slide:
          - _slide: two-column
          - _frame: right
          - _code:
              source: print("hi")
    """)
    assert 'print("hi")' in page_texts(reader)[0]


def test_pagebreak_inside_slide_is_ignored(tmp_path):
    reader = render(tmp_path, """
        _doc:
          slides: true
        One:
          - a
          - _pagebreak:
        Two:
          - b
    """)
    assert len(reader.pages) == 2


def test_template_switch_inside_slide_is_an_authoring_error():
    doc = {
        **SLIDE_DOC,
        "templates": {
            "content": {"margins": {"top": 20, "left": 20, "right": 20, "bottom": 20}},
            "other": {"margins": {"top": 20, "left": 20, "right": 20, "bottom": 20}},
        },
    }
    with pytest.raises(YMPrintSyntaxException, match="template"):
        slide_story({"A": ["a", {"_pagebreak": "other"}]}, doc=doc)


SLIDE_MAP_DECK = """
    _doc:
      page-size: [960, 540]
      slides: true
      templates:
        plain:
          margins: {top: 40, left: 60, right: 60, bottom: 40}
      layouts:
        split:
          title: [0, 0, 1, 0.2]
          left: [0, 0.25, 0.5, 0.75]
          right: {box: [480, 0.25, 360, 0.75], valign: middle}
    Cover:
      - Alpha
    Two sides:
      - _slide: split
      - Left text
      - _frame: right
      - Right text
"""


def test_a_render_maps_each_slide_and_its_frames(tmp_path):
    from ymprint import Ymprint

    src = tmp_path / "deck.yml"
    src.write_text(textwrap.dedent(SLIDE_MAP_DECK))
    event = Ymprint().render(src, output=tmp_path / "deck.pdf")
    slides = event.slides
    # Every layout the deck can use: the built-ins and its own.
    assert {"default", "title", "two-column", "split"} <= set(slides["layouts"])
    split = {f["name"]: f for f in slides["layouts"]["split"]["frames"]}
    assert list(split) == ["title", "left", "right"]
    assert split["right"]["box"] == [480.0, 0.25, 360.0, 0.75]
    # The content box is 840 x 460: 480 pt is 4/7 of its width.
    assert split["right"]["fraction"] == [round(480 / 840, 4), 0.25, round(360 / 840, 4), 0.75]
    assert split["right"]["valign"] == "middle"

    first, second = slides["pages"]
    assert (first["slide"], first["page"], first["title"], first["layout"]) == (1, 1, "Cover", "default")
    assert (second["page"], second["layout"], second["template"]) == (2, "split", "plain")
    assert second["size"] == [960.0, 540.0]
    frames = {f["name"]: f for f in second["frames"]}
    # Points from the page's top-left: the margins, then the frame's place in the box.
    assert frames["title"]["box"] == [60.0, 40.0, 840.0, 92.0]
    assert frames["left"]["box"] == [60.0, 40.0 + 115.0, 420.0, 345.0]
    assert frames["right"]["box"] == [60.0 + 480.0, 155.0, 360.0, 345.0]
    assert all(f["filled"] and f["scale"] == 1.0 for f in frames.values())


def test_the_slide_map_tells_a_shrunk_frame(tmp_path):
    from ymprint import Ymprint

    src = tmp_path / "deck.yml"
    many = "\n".join(f"      - Line {i} of a slide with far too much on it" for i in range(60))
    src.write_text(textwrap.dedent("""
        _doc:
          page-size: [960, 540]
          slides: true
        Too much:
    """) + many + "\n")
    event = Ymprint().render(src, output=tmp_path / "deck.pdf")
    (body,) = event.slides["pages"][0]["frames"]
    assert body["name"] == "body" and 0 < body["scale"] < 1


def test_a_report_has_no_slide_map(tmp_path):
    from ymprint import Ymprint

    src = tmp_path / "note.yml"
    src.write_text("Notes:\n  - Text\n")
    assert Ymprint().render(src, output=tmp_path / "note.pdf").slides is None
