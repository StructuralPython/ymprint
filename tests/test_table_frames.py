"""Tables from DataFrames: frames from any library become rows, without one being needed."""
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


class FakeArrow:
    """Stands in for a pyarrow Table."""
    def __init__(self, records):
        self.records, self.column_names = records, list(records[0])

    def to_pylist(self):
        return [dict(r) for r in self.records]


class FakeRelation:
    """Stands in for a DuckDB relation: columns and fetchall()."""
    columns = ["Member", "DCR"]

    def fetchall(self):
        return [("B1", 0.8), ("B2", 1.1)]


class FakeCuDF:
    def __init__(self, records):
        self.records, self.columns = records, list(records[0])

    def to_pandas(self):
        return FakePandas(self.records)


class OnlyArrowStream:
    def __arrow_c_stream__(self, requested_schema=None):  # pragma: no cover - never called without pyarrow
        raise NotImplementedError


def test_arrow_tables_query_results_and_to_pandas_frames_become_rows():
    rows = [{"Member": "B1", "DCR": 0.8}]
    assert frame_rows(FakeArrow(rows)) == rows
    assert frame_rows(FakeRelation()) == [{"Member": "B1", "DCR": 0.8}, {"Member": "B2", "DCR": 1.1}]
    assert frame_rows(FakeCuDF(rows)) == rows


def test_a_frame_that_needs_pyarrow_says_so(tmp_path, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_pyarrow(name, *args, **kwargs):
        if name.split(".")[0] in ("pyarrow", "pandas"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pyarrow)
    from ymprint.blocks import table_block
    from ymprint.errors import BlockError
    frame = OnlyArrowStream()
    assert frame_rows(frame) is frame
    with pytest.raises(BlockError, match="install pyarrow"):
        table_block.table_rows("_table", "$df", {"vars": {"df": frame}})


def test_real_dataframe_libraries_become_rows():
    """Each library that's installed (run with: uv run --with pandas --with polars --with pyarrow --with narwhals --with duckdb)."""
    import importlib.util
    want = [{"Member": "B1", "DCR": 0.8}, {"Member": "B2", "DCR": 1.1}]
    data = {"Member": ["B1", "B2"], "DCR": [0.8, 1.1]}
    tried = 0
    if importlib.util.find_spec("pandas"):
        import pandas as pd
        tried += 1
        assert frame_rows(pd.DataFrame(data)) == want
        if importlib.util.find_spec("pyarrow"):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # pandas 4 deprecates the interchange protocol; others still offer it
                assert frame_rows(pd.DataFrame(data).__dataframe__()) == want  # the interchange object alone
    if importlib.util.find_spec("polars"):
        import polars as pl
        tried += 1
        assert frame_rows(pl.DataFrame(data)) == want
        assert frame_rows(pl.DataFrame(data).lazy()) == want
    if importlib.util.find_spec("pyarrow"):
        import pyarrow as pa
        tried += 1
        table = pa.table(data)
        assert frame_rows(table) == want
        assert frame_rows(table.to_batches()[0]) == want
    if importlib.util.find_spec("narwhals") and importlib.util.find_spec("polars"):
        import narwhals as nw
        import polars as pl
        tried += 1
        assert frame_rows(nw.from_native(pl.DataFrame(data))) == want
    if importlib.util.find_spec("duckdb"):
        import duckdb
        tried += 1
        assert frame_rows(duckdb.sql("select 'B1' as Member, 0.8::double as DCR union all select 'B2', 1.1::double order by Member")) == want
    if not tried:
        pytest.skip("no DataFrame library installed")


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
