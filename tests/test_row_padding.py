"""`_tablestyle`'s row padding: `body.rows.padding` and `headers.row.padding`, over `cell-padding`."""
import pytest

from ymprint import config
from ymprint.config.config_loaders import load_report_config


def table_style(source):
    _, tablestyles, _ = load_report_config(source, None)
    return config.TableStyle.model_validate(tablestyles["_tablestyle"])


def padding(style):
    """The padding commands, in order: (kind, start, stop, amount)."""
    return [c for c in style.build().getCommands() if c[0].endswith("PADDING")]


def test_without_row_padding_only_cell_padding_applies():
    style = table_style({})
    assert style.body.rows.padding is None and style.headers.row.padding is None
    assert [c[1:3] for c in padding(style)] == [((0, 0), (-1, -1))] * 4


def test_a_number_pads_every_side_of_the_body_rows():
    style = table_style({"_tablestyle": {"body": {"rows": {"padding": 2}}}})
    body = [c for c in padding(style) if c[1] == (0, 1)]
    assert sorted(c[0] for c in body) == ["BOTTOMPADDING", "LEFTPADDING", "RIGHTPADDING", "TOPPADDING"]
    assert {c[3] for c in body} == {2}


def test_a_mapping_changes_only_its_sides_and_comes_after_cell_padding():
    style = table_style({"_tablestyle": {"headers": {"row": {"padding": {"top": 1, "bottom": 1.5}}}}})
    commands = padding(style)
    header = [c for c in commands if c[1:3] == ((0, 0), (-1, 0))]
    assert header == [("TOPPADDING", (0, 0), (-1, 0), 1), ("BOTTOMPADDING", (0, 0), (-1, 0), 1.5)]
    # Later ReportLab commands win: the header's come after the cells'.
    assert commands.index(header[0]) > 3
    # The other rows keep cell-padding.
    assert style.cell_padding.top == 7.5


def test_a_bad_padding_is_an_error():
    with pytest.raises(Exception):
        table_style({"_tablestyle": {"body": {"rows": {"padding": "small"}}}})


def test_row_padding_renders(tmp_path):
    from ymprint import Ymprint

    doc = tmp_path / "doc.yml"
    doc.write_text(
        "_tablestyle:\n  body:\n    rows:\n      padding: {top: 1, bottom: 1}\n"
        "Loads:\n  - - {case: D, w: 1.2}\n    - {case: L, w: 2.4}\n"
    )
    event = Ymprint().render(doc, tmp_path / "out.pdf", discover_config=False)
    assert event.pdf.exists()
