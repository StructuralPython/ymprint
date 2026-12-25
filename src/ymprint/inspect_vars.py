"""
A document's variables, for an editor: renders it once (to a temporary PDF)
and reports what it defined::

    {"vars": [{name, type, repr, source, children, ...}], "blocks": [...],
     "templates": {...}, "error": ...}

- "vars": every variable when the render ended, with where it came from
  (``_vars``, ``_data``, the block that created it, an import...).
- "blocks": for each block, the names that existed before it ran
  ("available") and those it created ("defined"): what a ``{{ }}`` at that
  point can use. A partial's blocks are marked ``"include": true``. Each
  ``_include`` is reported too, with the names it left in the document
  (a namespace's name, or what the partial set), so a block after it knows them.
- "templates": each ``{{ }}`` expression, evaluated where the document uses
  it: what the PDF shows, and whether a name in it is undefined there.
- "error": why the render stopped, if it did; what ran before is still reported.

A `_py` block's entry in "blocks" also has its "outputs" (what it printed and
showed, see :mod:`ymprint.outputs`) and "ms", its run time.

:func:`reporting` records all this during any render of the document, so an
editor can get the PDF and the report from one run (``ym daemon``'s ``render``
with ``"report": true``); :func:`inspect_document` renders once just to report.

It runs inside the application that renders the document, so a custom app's
blocks, templates, fonts and hooks all apply. ``ym daemon`` answers an
``inspect`` request with it; YmStudio used to run its own copy of this code
under plain ymprint.
"""
from __future__ import annotations

import dataclasses
import functools
import html
import re
import sys
import tempfile
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Optional

if TYPE_CHECKING:
    from .app import Ymprint

MAX_REPR = 160
MAX_CHILDREN = 40
MAX_DEPTH = 3

TEMPLATE = re.compile(r"\{\{(.*?)\}\}", re.S)
PROSE = {"convert_paragraph", "_list_item_text"}  # headings, paragraphs and list items


def short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_REPR else text[: MAX_REPR - 1] + "…"


def children_of(value, depth: int):
    """Keys, items or public attributes, so an editor can complete `x.` paths."""
    if depth >= MAX_DEPTH:
        return None
    items = None
    if isinstance(value, Mapping):
        items = [(str(k), "item", v) for k, v in list(value.items())[:MAX_CHILDREN]]
    elif isinstance(value, (list, tuple)):
        items = [(str(i), "index", v) for i, v in enumerate(value[:MAX_CHILDREN])]
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        items = [(f.name, "attr", getattr(value, f.name, None)) for f in dataclasses.fields(value)][:MAX_CHILDREN]
    elif hasattr(value, "model_fields") and not isinstance(value, type):  # a pydantic model (not its class)
        items = [(n, "attr", getattr(value, n, None)) for n in list(type(value).model_fields)[:MAX_CHILDREN]]
    if items is None:
        return None
    return [describe(name, v, depth + 1, step=step) for name, step, v in items]


def describe(name: str, value, depth: int = 0, **extra) -> dict:
    try:
        text = repr(value) if not isinstance(value, str) else value
    except Exception as exc:  # a repr that fails must not take the report down
        text = f"<repr failed: {exc}>"
    out = {"name": name, "type": type(value).__name__, "repr": short(text), **extra}
    if isinstance(value, (bool, int, float, str)) or value is None:
        out["json"] = value
    try:
        kids = children_of(value, depth)
    except Exception:  # an object that can't be walked is shown without its children
        kids = None
    if kids:
        out["children"] = kids
        out["length"] = len(value) if hasattr(value, "__len__") else len(kids)
    return out


def norm_expr(expr: str) -> str:
    """An expression as an editor keys it: no whitespace control, single spaces."""
    return " ".join(expr.strip().strip("-").split())


def inside_include() -> bool:
    """Whether a partial (`_include`) is being built right now: its blocks aren't the document's."""
    frame = sys._getframe(2)
    while frame is not None:
        if frame.f_code.co_name == "build_include" and frame.f_globals.get("__name__") == "ymprint.includes":
            return True
        frame = frame.f_back
    return False


def plain_text(rendered_input: str) -> str:
    """The text an editor shows for a line: inline Markdown's tags and entities stripped."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", rendered_input)).split())


@contextmanager
def watching_templates(evaluations: dict, running: list):
    """
    While active, every `{{ }}` ymprint renders is also evaluated on its own,
    with the same variables: the text the PDF shows ("output"), and whether a
    name in it is undefined there. ymprint's environment prints an undefined
    name as written; a strict overlay of it (same filters) tells them apart.
    """
    from collections import ChainMap

    from jinja2 import StrictUndefined
    from jinja2.exceptions import UndefinedError

    from . import content_converters as cc
    from .blocks import table_block

    strict = cc.jinja_env.overlay(undefined=StrictUndefined)
    original = cc.render_template
    original_table = table_block.render_template

    def run(env, source, variables):
        template = env.from_string(source)
        context = template.new_context(ChainMap(variables, template.globals), shared=True)
        return env.concat(template.root_render_func(context))

    def evaluate(expr, variables) -> dict:
        source = "{{ " + expr + " }}"
        entry: dict[str, Any] = {}
        try:
            entry["output"] = run(cc.jinja_env, source, variables)
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            return entry
        try:
            run(strict, source, variables)
        except UndefinedError as exc:
            entry["undefined"] = str(exc)
        except Exception:
            pass
        return entry

    def render_template(text, variables):
        caller = sys._getframe(1).f_code.co_name
        if "{{" in text:
            # Text rendered while a block runs is that block's (a _p's content, a
            # _table cell), even when it goes through convert_paragraph.
            where = "_include" if inside_include() else running[-1] if running else "prose" if caller in PROSE else caller
            line = plain_text(text)
            for pos, m in enumerate(TEMPLATE.finditer(text)):
                expr = norm_expr(m.group(1))
                entry = evaluate(expr, variables)
                entry.update(where=where, text=line, pos=pos)
                evaluations.setdefault(expr, []).append(entry)
        return original(text, variables)

    cc.render_template = render_template
    table_block.render_template = render_template  # it imported the name itself
    try:
        yield
    finally:
        cc.render_template = original
        table_block.render_template = original_table


def watched_blocks(registry, blocks: list, running: list, capture=None):
    """A copy of 'registry' whose blocks record the names around each one (and, with 'capture', their outputs)."""
    registry = registry.copy()
    for code in registry.codes():
        convert = registry.get(code)
        if hasattr(convert, "load"):
            try:
                convert = convert.load()
            except Exception:
                continue

        def wrapped(block_key, block_value, context, _convert=convert):
            before = set(context["vars"].keys())
            entry = {"key": block_key, "available": sorted(before)}
            if inside_include():
                entry["include"] = True  # a partial's block: not one of the document's
            blocks.append(entry)
            running.append(block_key)
            previous = capture.entry if capture is not None else None
            if capture is not None:
                capture.entry = entry  # a _py run attaches its outputs here
            try:
                return _convert(block_key, block_value, context)
            finally:
                running.pop()
                if capture is not None:
                    capture.entry = previous
                entry["defined"] = sorted(n for n in set(context["vars"].keys()) - before if not n.startswith("__"))

        functools.update_wrapper(wrapped, convert)
        wrapped.__dict__.update(getattr(convert, "__dict__", {}))
        registry.register(code, wrapped, override=True)
    return registry


@contextmanager
def watching_includes(blocks: list):
    """Records each `_include` as a block: the names before it, and those it left."""
    from . import story_builder

    original = story_builder.build_include

    def build_include(key, value, context, *args, **kwargs):
        before = set(context["vars"].keys())
        entry = {"key": key, "available": sorted(before)}
        if inside_include():
            entry["include"] = True  # an _include inside a partial
        blocks.append(entry)
        try:
            return original(key, value, context, *args, **kwargs)
        finally:
            entry["defined"] = sorted(n for n in set(context["vars"].keys()) - before if not n.startswith("__"))

    story_builder.build_include = build_include
    try:
        yield
    finally:
        story_builder.build_include = original


class Report:
    """What :func:`reporting` records during a render; :meth:`result` gives the report."""

    def __init__(self, source: Path, text: str, capture):
        self.source = source
        self.text = text
        self.capture = capture
        self.context: Optional[dict] = None
        self.blocks: list[dict] = []
        self.running: list[str] = []  # the block keys being converted, innermost last
        self.evaluations: dict = {}

    def restart(self, context: dict) -> None:
        """A render began (again: a locked destination renders twice): start the record over."""
        self.context = context
        self.blocks.clear()
        self.evaluations.clear()
        self.capture.runs.clear()

    def result(self, error: Optional[str] = None) -> dict:
        """The report (see the module's docstring), with 'error' as why the render stopped."""
        from .yaml_loader import load_yaml_text

        blocks = self.blocks
        for entry in blocks:
            run = entry.pop("run", None)
            if run is not None:
                entry.update(run.report())
        context = self.context
        if context is None:
            return {"vars": [], "blocks": blocks, "templates": self.evaluations, "error": error or "The document did not load."}
        vars_ = context["vars"]

        try:
            data = load_yaml_text(self.text, self.source) or {}
        except Exception:
            data = {}
        declared = set((data.get("_vars") or {}).keys()) if isinstance(data, dict) else set()

        catalog = getattr(vars_, "catalog", None)
        data_names = set(catalog.names()) if catalog is not None else set()
        created_by: dict[str, str] = {}
        for b in blocks:
            for name in b.get("defined", []):
                created_by.setdefault(name, b["key"])

        names = list(vars_.keys()) + [n for n in sorted(data_names) if n not in vars_]
        out = []
        for name in names:
            if name.startswith("__"):
                continue
            try:
                value = vars_[name]  # loads a data source that wasn't used yet
            except Exception as exc:
                out.append({"name": name, "type": "error", "repr": short(str(exc)), "source": "_data"})
                continue
            if type(value).__name__ == "module" or callable(value) and not hasattr(value, "__dict__"):
                kind = "import"
            elif name in declared:
                kind = "_vars"
            elif name in data_names:
                kind = "_data"
            elif name == "ym":
                kind = "ym"
            elif name in created_by:
                kind = created_by[name]
            else:
                kind = "runtime"
            if type(value).__name__ == "module":
                out.append({"name": name, "type": "module", "repr": value.__name__, "source": created_by.get(name, kind)})
                continue
            out.append(describe(name, value, source=kind))
        return {"vars": out, "blocks": blocks, "templates": self.evaluations, "error": error}


@contextmanager
def reporting(app: "Ymprint", source: str | Path, text: Optional[str] = None) -> Iterator[Report]:
    """
    While active, renders by 'app' record what :func:`inspect_document`
    reports, `_py` outputs included; :meth:`Report.result` gives it afterwards.
    'text' is the document's text if it isn't the file's. The application is
    left as it was.
    """
    from . import outputs

    source = Path(source).resolve()
    if text is None:
        text = source.read_text(encoding="utf-8-sig")
    original_blocks = app.render_blocks
    with outputs.capturing() as capture:
        report = Report(source, text, capture)

        def keep_context(event, context):
            report.restart(context)

        app.hooks.on_context.append(keep_context)
        app.render_blocks = lambda: watched_blocks(original_blocks(), report.blocks, report.running, capture)  # type: ignore[method-assign]
        try:
            with watching_templates(report.evaluations, report.running), watching_includes(report.blocks):
                yield report
        finally:
            app.hooks.on_context.remove(keep_context)
            if "render_blocks" in vars(app):
                del app.render_blocks
            else:  # an app that set it on the instance itself
                app.render_blocks = original_blocks  # type: ignore[method-assign]


def inspect_document(app: "Ymprint", source: str | Path, text: Optional[str] = None) -> dict:
    """
    Renders the document at 'source' once with 'app' (its 'text' instead of the
    file's, if given) and reports its variables; see the module's docstring.
    The application is left as it was.
    """
    error = None
    with reporting(app, source, text) as report, tempfile.TemporaryDirectory() as tmp:
        try:
            app.render(report.source, text=report.text, output=Path(tmp) / "inspect.pdf")
        except Exception as exc:  # report what was defined before the failure
            error = f"{type(exc).__name__}: {exc}"
    return report.result(error)
