"""Tables from DataFrames: pandas and polars frames become rows without either being needed."""
import pathlib
import textwrap

import pymupdf as mu
import pytest

from ymprint.content_converters import frame_rows
from ymprint.report_reader import load_report


class RangeIndex:
    """Stands in for pandas' default index (0, 1, 2...)."""
    def __init__(self, name=None, start=0, step=1):
        self.name, self.start, self.step = name, start, step


class FakePandas:
    def __init__(self, records, index=None):
        self.records = records
        self.columns = list(records[0])
        self.index = index if index is not None else RangeIndex()

    def to_dict(self, orient):
        assert orient == "records"
        return [dict(r) for r in self.records]

    def reset_index(self):
        return FakePandas([{"index": i, **r} for i, r in enumerate(self.records)])


class FakePolars:
    def __init__(self, records):
        self.records = records
        self.columns = list(records[0])

    def to_dicts(self):
        return [dict(r) for r in self.records]


def test_polars_frames_become_rows_with_text_column_names():
    assert frame_rows(FakePolars([{"a": 1, 2: "x"}])) == [{"a": 1, "2": "x"}]


def test_pandas_frames_drop_the_default_index_and_keep_any_other():
    rows = [{"Member": "B1", "DCR": 0.8}]
    assert frame_rows(FakePandas(rows)) == rows
    assert frame_rows(FakePandas(rows, index=RangeIndex(name="n"))) == [{"index": 0, **rows[0]}]
    assert frame_rows(FakePandas(rows, index=object())) == [{"index": 0, **rows[0]}]


def test_anything_else_is_left_alone():
    rows = [{"a": 1}]
    assert frame_rows(rows) is rows
    assert frame_rows("text") == "text"


def render_text(tmp_path: pathlib.Path, source: str) -> str:
    src = tmp_path / "doc.yml"
    src.write_text(textwrap.dedent(source))
    load_report(src, tmp_path / "doc.pdf", None)
    return "".join(page.get_text() for page in mu.open(tmp_path / "doc.pdf"))


def test_a_frame_renders_as_a_table_in_both_forms(tmp_path):
    text = render_text(tmp_path, """
        Frames:
          - _py:
              echo: false
              source: |
                class Frame:
                    columns = ["Member", "DCR"]
                    def to_dicts(self):
                        return [{"Member": "B01", "DCR": 0.81}, {"Member": "B02", "DCR": 1.07}]
                df = Frame()
          - $df
          - _table:
              data: $df
              format: {DCR: "{:.1f}"}
              sort: [-DCR]
    """)
    assert text.count("B01") == 2 and "0.81" in text and "1.1" in text


def test_a_real_pandas_frame(tmp_path):
    pytest.importorskip("pandas")
    text = render_text(tmp_path, """
        Frames:
          - _py:
              echo: false
              source: |
                import pandas as pd
                df = pd.DataFrame({"DCR": [0.5, 0.9]}, index=pd.Index(["B1", "B2"], name="Member"))
          - _table: {data: $df}
    """)
    assert "Member" in text and "B2" in text and "0.9" in text
