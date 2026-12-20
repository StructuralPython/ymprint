"""What a _py block printed and showed, captured for an editor's output areas."""
import base64
import pathlib
import textwrap

import pytest

from ymprint import outputs
from ymprint import report_reader  # noqa: F401  (registers blocks)
from ymprint.blocks import convert_blocks
from ymprint.config.config_loaders import load_report_config
from ymprint.context_builder import build_context
from ymprint.errors import PythonBlockError

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def ctx():
    styles, tbl, doc = load_report_config()
    context = build_context({}, styles, doc, tbl, {}, REPO_ROOT / "report.yml", REPO_ROOT / "report.pdf", None)
    if "ym" not in context["vars"]:
        from ymprint.data_sources import YmContext

        context["vars"]["ym"] = YmContext(project_root=REPO_ROOT, source=None)
    return context


def run(ctx, source, **params):
    """Run one _py block with outputs captured; its BlockRun."""
    with outputs.capturing() as capture:
        convert_blocks("_py", {"source": textwrap.dedent(source), "echo": False, **params}, ctx)
    assert len(capture.runs) == 1
    return capture.runs[0]


def displays(r):
    return [o for o in r.outputs if o["type"] == "display"]


def test_prints_go_to_the_output_not_the_terminal(ctx, capsys):
    r = run(ctx, """
        import sys
        print("one")
        print("two [kN]")
        print("oops", file=sys.stderr)
    """)
    assert r.outputs[:2] == [
        {"type": "stream", "name": "stdout", "text": "one\ntwo [kN]\n"},
        {"type": "stream", "name": "stderr", "text": "oops\n"},
    ]
    assert r.ms is not None
    out, err = capsys.readouterr()
    assert "one" not in out and "oops" not in err


def test_without_a_capture_nothing_changes(ctx, capsys):
    convert_blocks("_py", {"source": "print('hello')\n3 + 4", "echo": False}, ctx)
    assert capsys.readouterr().out == "hello\n"


def test_a_program_the_block_starts_is_captured_too(ctx):
    r = run(ctx, """
        import subprocess, sys
        subprocess.run([sys.executable, "-c", "print('from a program')"])
    """)
    assert any("from a program" in o.get("text", "") for o in r.outputs)


def test_a_programs_output_keeps_its_place_among_the_blocks_outputs(ctx):
    r = run(ctx, """
        import subprocess, sys
        print("before")
        subprocess.run([sys.executable, "-c", "print('from a program')"])
        ym.display("shown")
        print("after")
    """)
    texts = [o.get("text") or o.get("data") for o in r.outputs]
    assert texts == ["before\nfrom a program\n", "'shown'", "after\n"]


def test_the_last_bare_expression_is_shown(ctx):
    r = run(ctx, """
        x = 2
        {"x": x, "items": [1, 2, 3]}
    """)
    [d] = displays(r)
    assert d["mime"] == "text/plain" and d["type_name"] == "dict"
    assert "'items': [1, 2, 3]" in d["data"]


def test_the_last_expression_runs_once_and_its_names_stay(ctx):
    run(ctx, """
        calls = []
        calls.append(1)
    """)
    assert ctx["vars"]["calls"] == [1]


def test_none_a_semicolon_or_an_assignment_shows_nothing(ctx):
    assert displays(run(ctx, "print('x')")) == []  # print returns None
    assert displays(run(ctx, "1 + 1;")) == []
    assert displays(run(ctx, "1 + 1  ; # hidden")) == []
    assert displays(run(ctx, "y = 3")) == []


def test_a_namespaced_block_shows_its_own_names(ctx):
    r = run(ctx, "z = 5\nz * 2", namespace="calc")
    assert displays(r)[0]["data"] == "10"
    assert ctx["vars"]["calc"]["z"] == 5


class Html:
    def _repr_html_(self):
        return "<table><tr><td>1</td></tr></table>"


class Scripted:
    def _repr_html_(self):
        return '<div id="p"></div><script>draw("p")</script>'

    def __repr__(self):
        return "Scripted()"


class Latex:
    def _repr_latex_(self):
        return r"$\alpha$"

    def __repr__(self):
        return "Latex()"


class Png:
    def _repr_png_(self):
        return b"\x89PNG fake"


class Bundle:
    def _repr_mimebundle_(self, include=None, exclude=None):
        return {"text/plain": "plain", "image/svg+xml": "<svg/>"}, {}


class Markdown:
    def _repr_markdown_(self):
        return "**bold**"


class Broken:
    def _repr_html_(self):
        raise ValueError("no")

    def __repr__(self):
        return "Broken()"


@pytest.mark.parametrize("cls, mime, data", [
    (Html, "text/html", "<table><tr><td>1</td></tr></table>"),
    (Png, "image/png", base64.b64encode(b"\x89PNG fake").decode()),
    (Bundle, "image/svg+xml", "<svg/>"),
    (Markdown, "text/plain", "**bold**"),
    (Latex, "text/plain", "Latex()"),  # never LaTeX
])
def test_a_value_shows_in_its_richest_usable_format(cls, mime, data):
    item = outputs.display_item(cls())
    assert (item["mime"], item["data"]) == (mime, data)
    assert "note" not in item


def test_html_that_needs_scripts_falls_back_with_a_note():
    item = outputs.display_item(Scripted())
    assert item["mime"] == "text/plain" and item["data"] == "Scripted()"
    assert "Interactive output isn't shown" in item["note"]


def test_a_display_method_that_raises_falls_back_with_a_note():
    item = outputs.display_item(Broken())
    assert item["data"] == "Broken()"
    assert "_repr_html_ raised ValueError: no" in item["note"]


def test_a_class_is_shown_by_its_repr_not_its_methods():
    assert outputs.display_item(Html)["mime"] == "text/plain"


def test_a_figure_shows_as_the_svg_that_prints(ctx):
    pytest.importorskip("matplotlib")
    from matplotlib.figure import Figure

    from ymprint.blocks.matplotfig_block import figure_svg

    fig = Figure(figsize=(2, 1))
    fig.subplots().plot([0, 1], [1, 0])
    item = outputs.display_item(fig)
    assert item["mime"] == "image/svg+xml"
    assert item["data"] == figure_svg(fig).decode()


def test_ym_display_shows_values_in_order_with_prints(ctx):
    r = run(ctx, """
        print("before")
        ym.display({"a": 1})
        print("after")
        "last"
    """)
    kinds = [(o["type"], o.get("text") or o.get("data")) for o in r.outputs]
    assert kinds == [("stream", "before\n"), ("display", "{'a': 1}"), ("stream", "after\n"), ("display", "'last'")]


def test_ym_display_does_nothing_outside_an_editor(ctx, capsys):
    convert_blocks("_py", {"source": "ym.display(3)", "echo": False}, ctx)
    assert capsys.readouterr().out == ""


def test_an_error_is_recorded_after_what_ran_and_still_raised(ctx):
    with outputs.capturing() as capture:
        with pytest.raises(PythonBlockError) as info:
            convert_blocks("_py", {"source": "print('ran')\nx = 1\n1 / 0", "echo": False}, ctx)
    r = capture.runs[0]
    assert r.outputs[0]["text"] == "ran\n"
    assert r.outputs[-1]["type"] == "error" and "ZeroDivisionError" in r.outputs[-1]["text"]
    # The failing line keeps its number in the traceback.
    tb = info.value.original.__traceback__
    while tb.tb_next:
        tb = tb.tb_next
    assert tb.tb_lineno == 3


def test_a_syntax_error_is_still_a_python_block_error(ctx):
    with pytest.raises(PythonBlockError):
        convert_blocks("_py", {"source": "x = (", "echo": False}, ctx)


def test_long_output_keeps_its_start_and_says_it_was_cut(ctx, monkeypatch):
    monkeypatch.setattr(outputs, "MAX_TEXT_LINES", 10)
    r = run(ctx, "for i in range(100):\n    print(i)")
    text = "".join(o["text"] for o in r.outputs if o["type"] == "stream")
    assert text.startswith("0\n1\n") and "99" not in text
    assert "output cut" in text


def test_a_value_too_big_to_send_is_noted(ctx, monkeypatch):
    monkeypatch.setattr(outputs, "MAX_ITEM_BYTES", 10)
    [d] = displays(run(ctx, "'x' * 100"))
    assert d["data"] == "<str>" and "over the" in d["note"]


def test_a_render_has_a_cap_on_all_its_outputs(ctx, monkeypatch):
    monkeypatch.setattr(outputs, "MAX_RENDER_BYTES", 50)
    [d] = displays(run(ctx, "'y' * 100"))
    assert "this render's outputs passed" in d["note"]
