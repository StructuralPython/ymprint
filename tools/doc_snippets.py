"""
Renders the YAML snippets in the docs and puts a picture of each under it.

    uv run python tools/doc_snippets.py render      # render every snippet to docs/_static/snippets/
    uv run python tools/doc_snippets.py insert      # add the pictures under their snippets
    uv run python tools/doc_snippets.py list        # show every snippet and its status

Each ```yaml block in docs/ is rendered as a document with ymprint (in live mode),
drawn with PyMuPDF, cropped to its content and saved as
docs/_static/snippets/<page>-<n>.png, where <n> counts the page's yaml blocks from 1.
Several pages are stacked. Files a snippet refers to (images, backgrounds, data) come
from tools/snippet_assets/, copied next to the snippet before it renders.

A snippet can carry instructions in an HTML comment on the line before it, which the
docs don't show:

    <!-- snippet: skip a project config; it draws nothing -->
    <!-- snippet: wrap before=styles.yml after=@guide-configuration-4 vars=beam -->

- `skip REASON`: no picture.
- `wrap`: the snippet is a fragment (list items or a block); it is put under a heading
  that is drawn in white and cropped away.
- `before=` / `after=`: YAML merged in before or after the snippet: a file in
  tools/snippet_assets/preludes/, or `@<id>`, another snippet (with its own `wrap`).
- `vars=NAME`: Python variables from tools/snippet_assets/vars/NAME.py (`VARS`).

Slides (`slides: true`) keep their whole page; everything else is cropped to content.
Work folders go under $YM_SNIPPET_WORK if set, else the system's temporary folder.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import textwrap
import warnings

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
OUT = DOCS / "_static" / "snippets"
ASSETS = pathlib.Path(__file__).resolve().parent / "snippet_assets"
REPORT = OUT / "report.json"
SKIP_PAGES = {"examples.md", "README.md"}
FENCE = re.compile(r"^```yaml[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
PICTURE = re.compile(
    r"\n\n```\{image\} /_static/snippets/[\w.-]+\.png\n(?::[^\n]*\n)*```", re.S
)
DPI = 144
PAD = 24  # pixels of white kept around the content


def pages() -> list[pathlib.Path]:
    return sorted(p for p in DOCS.rglob("*.md") if "_build" not in p.parts and p.name not in SKIP_PAGES)


def snippet_id(page: pathlib.Path, n: int) -> str:
    stem = page.relative_to(DOCS).with_suffix("").as_posix().replace("/", "-")
    return f"{stem}-{n}"


def snippets(page: pathlib.Path):
    """(id, text, start, end, directive) for each yaml block on 'page'."""
    source = page.read_text(encoding="utf-8")
    for n, match in enumerate(FENCE.finditer(source), 1):
        before = source[: match.start()].rstrip().splitlines()[-1:] or [""]
        directive = before[0].strip() if before[0].strip().startswith("<!--") else ""
        yield snippet_id(page, n), match.group(1), match.start(), match.end(), directive


WRAP_KEY = "__snippet__"
INVISIBLE = "<font color='#FFFFFF'>.</font>"


def options(directive: str) -> dict:
    match = re.search(r"snippet:\s*(.*?)\s*-->", directive)
    words = match.group(1).split() if match else []
    result = {"wrap": False, "before": [], "after": [], "vars": [], "skip": None}
    for i, word in enumerate(words):
        if word == "skip":
            result["skip"] = " ".join(words[i + 1:]) or "skipped"
            break
        if word == "wrap":
            result["wrap"] = True
        elif "=" in word:
            key, value = word.split("=", 1)
            result[key].append(value)
    return result


def yaml():
    from ruamel.yaml import YAML

    y = YAML()
    y.width = 4096
    return y


def load(text: str):
    import io

    return yaml().load(io.StringIO(text))


def wrapped(text: str):
    """The snippet as a mapping: as written, or under WRAP_KEY when it is a fragment."""
    data = load(textwrap.dedent(text))
    if isinstance(data, list):
        return {WRAP_KEY: data}
    return {WRAP_KEY: [data]}


def piece(ref: str, by_id: dict):
    if ref.startswith("@"):
        text, directive = by_id[ref[1:]]
        return wrapped(text) if options(directive)["wrap"] else load(text)
    return load((ASSETS / "preludes" / ref).read_text(encoding="utf-8"))


def merge(into, data):
    for key, value in (data or {}).items():
        if key in into and isinstance(into[key], dict) and isinstance(value, dict):
            merge(into[key], value)
        elif key in into and isinstance(into[key], list) and isinstance(value, list):
            into[key].extend(value)
        else:
            into[key] = value
    return into


def build_source(text: str, opts: dict, by_id: dict) -> str:
    import io

    from ruamel.yaml.comments import CommentedMap

    parts = [piece(ref, by_id) for ref in opts["before"]]
    parts.append(wrapped(text) if opts["wrap"] else load(text))
    parts += [piece(ref, by_id) for ref in opts["after"]]
    if not opts["before"] and not opts["after"] and not opts["wrap"]:
        return text
    document = CommentedMap()
    # Front matter (keys starting with "_" other than WRAP_KEY) first, content after.
    for part in parts:
        merge(document, {k: v for k, v in (part or {}).items() if k.startswith("_") and k != WRAP_KEY})
    for part in parts:
        merge(document, {k: v for k, v in (part or {}).items() if not k.startswith("_") or k == WRAP_KEY})
    if WRAP_KEY in document:
        items = list(document.items())
        document = CommentedMap((INVISIBLE if k == WRAP_KEY else k, v) for k, v in items)
    out = io.StringIO()
    yaml().dump(document, out)
    return out.getvalue()


def python_vars(names: list[str]) -> dict:
    import runpy

    result = {}
    for name in names:
        result.update(runpy.run_path(str(ASSETS / "vars" / f"{name}.py"))["VARS"])
    return result


def render_one(sid: str, text: str, directive: str, by_id: dict) -> dict:
    from ymprint import Ymprint

    opts = options(directive)
    if opts["skip"]:
        return {"status": "skipped", "why": opts["skip"]}
    work_root = os.environ.get("YM_SNIPPET_WORK")
    if work_root:
        pathlib.Path(work_root).mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix=f"{sid}-", dir=work_root))
    shutil.copytree(ASSETS, work, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("preludes", "vars", "make_assets.py"))
    source = work / "snippet.yml"
    # A line that is only "..." elides code in the docs; it isn't part of the example.
    text = re.sub(r"^[ \t]*(- )?\.\.\.[ \t]*\n", "", text, flags=re.M)
    source.write_text(build_source(text, opts, by_id), encoding="utf-8")
    pdf = work / "snippet.pdf"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            Ymprint().render(source, pdf, mode="live", vars=python_vars(opts["vars"]) or None)
    except Exception as exc:  # noqa: BLE001 - every failure is reported
        return {"status": "failed", "why": f"{type(exc).__name__}: {exc}".splitlines()[0][:300]}
    images = page_images(pdf, work / "shots")
    slides = bool(re.search(r"^\s*slides:\s*true", source.read_text(), re.M))
    picture = stack(images, crop=not slides)
    if picture is None:
        return {"status": "empty", "why": "rendered nothing"}
    OUT.mkdir(parents=True, exist_ok=True)
    picture.save(OUT / f"{sid}.png", optimize=True)
    return {"status": "rendered", "pages": len(images)}


def page_images(pdf: pathlib.Path, folder: pathlib.Path) -> list[pathlib.Path]:
    """Each page of 'pdf' as a PNG at DPI in 'folder', in page order."""
    import pymupdf

    folder.mkdir(parents=True, exist_ok=True)
    images = []
    with pymupdf.open(pdf) as doc:
        for number, page in enumerate(doc, 1):
            path = folder / f"page-{number}.png"
            page.get_pixmap(dpi=DPI).save(path)
            images.append(path)
    return images


def stack(images, crop=True):
    from PIL import Image, ImageChops

    crops = []
    for path in images:
        page = Image.open(path).convert("RGB")
        background = Image.new("RGB", page.size, (255, 255, 255))
        box = ImageChops.difference(page, background).getbbox()
        if box is None:
            continue
        if not crop:
            crops.append(page.resize((page.width // 2, page.height // 2)) if page.width > 1600 else page)
            continue
        left, top, right, bottom = box
        crops.append(page.crop((max(0, left - PAD), max(0, top - PAD),
                                min(page.width, right + PAD), min(page.height, bottom + PAD))))
    if not crops:
        return None
    gap = 16
    width = max(c.width for c in crops)
    height = sum(c.height for c in crops) + gap * (len(crops) - 1)
    sheet = Image.new("RGB", (width, height), (226, 230, 236))
    y = 0
    for crop in crops:
        sheet.paste(crop, (0, y))
        y += crop.height + gap
    return sheet


def render(only: str | None = None) -> None:
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    by_id = {sid: (text, directive) for page in pages() for sid, text, _, _, directive in snippets(page)}
    for page in pages():
        for sid, text, _, _, directive in snippets(page):
            if only and only not in sid:
                continue
            result = render_one(sid, text, directive, by_id)
            report[sid] = result
            print(f"{result['status']:9} {sid}  {result.get('why', '')}")
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")


def insert() -> None:
    report = json.loads(REPORT.read_text())
    for page in pages():
        source = page.read_text(encoding="utf-8")
        # Take out pictures from an earlier run, then add the current ones.
        source = PICTURE.sub("", source)
        pieces, at = [], 0
        for sid, _, _, end, _ in snippets_in(source, page):
            pieces.append(source[at:end])
            at = end
            if report.get(sid, {}).get("status") == "rendered":
                # 144 dpi pictures shown at 96 CSS px per inch: their printed size.
                width = picture_width(OUT / f"{sid}.png") * 96 // DPI
                pieces.append(
                    f"\n\n```{{image}} /_static/snippets/{sid}.png\n"
                    f":alt: The snippet above, rendered by ymprint\n"
                    f":class: ym-snippet-shot\n:width: {width}px\n```"
                )
        pieces.append(source[at:])
        new = "".join(pieces)
        if new != page.read_text(encoding="utf-8"):
            page.write_text(new, encoding="utf-8")
            print("updated", page.relative_to(ROOT))


def picture_width(path: pathlib.Path) -> int:
    from PIL import Image

    with Image.open(path) as image:
        return image.width


def snippets_in(source: str, page: pathlib.Path):
    for n, match in enumerate(FENCE.finditer(source), 1):
        yield snippet_id(page, n), match.group(1), match.start(), match.end(), ""


def show() -> None:
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    for page in pages():
        for sid, text, *_ in snippets(page):
            result = report.get(sid, {"status": "-"})
            print(f"{result['status']:9} {sid:40} {text.splitlines()[0][:60]}")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "list"
    if command == "render":
        render(sys.argv[2] if len(sys.argv) > 2 else None)
    elif command == "insert":
        insert()
    else:
        show()
