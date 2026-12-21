import io
import os
import pathlib
import re
import shutil
import time
from dataclasses import replace

import pymupdf as mu
from .config_loaders import config_base_dir, config_layer_paths
from ..errors import BackgroundNotFoundError

# Seconds to keep retrying when the destination PDF is locked. A sync client such
# as the Egnyte Drive client can hold a freshly written file open while it uploads.
# (A viewer that only blocks replacing the file, such as Okular on Windows, is
# handled by overwriting it in place.)
LOCK_TIMEOUT = 2.0
LOCK_RETRY_DELAY = 0.25


class DestinationLockedError(PermissionError):
    """The destination PDF is held open by another program and cannot be replaced."""

    def __init__(self, path: pathlib.Path, original: OSError):
        super().__init__(f"{path} is locked by another program: {original}")
        self.path = path
        self.original = original


def staging_path(destination: pathlib.Path) -> pathlib.Path:
    """The temporary file written next to 'destination' before it is swapped in."""
    return destination.with_name(f"{destination.stem}.tmp{destination.suffix}")


def replace_destination(staged: pathlib.Path, destination: pathlib.Path, timeout: float | None = None) -> None:
    """
    Moves 'staged' over 'destination', retrying for 'timeout' seconds (default
    LOCK_TIMEOUT) while the destination is locked. If the destination can be
    written but not replaced, its contents are overwritten in place instead.
    Raises DestinationLockedError, after removing 'staged', if it is still locked.
    """
    deadline = time.monotonic() + (LOCK_TIMEOUT if timeout is None else timeout)
    while True:
        try:
            os.replace(staged, destination)
            return
        except PermissionError:
            # A viewer such as Okular on Windows keeps the PDF open and allows
            # writes but not replacing it, so overwrite its contents instead.
            try:
                shutil.copyfile(staged, destination)
                staged.unlink(missing_ok=True)
                return
            except PermissionError as exc:
                if time.monotonic() >= deadline:
                    staged.unlink(missing_ok=True)
                    raise DestinationLockedError(destination, exc) from exc
                time.sleep(LOCK_RETRY_DELAY)


def overlay_pdf_background(
    document_path: pathlib.Path | io.BytesIO,
    pdf_background_streams: dict[str, io.BytesIO | None],
    destination_path: pathlib.Path | io.BytesIO,
    context: dict,
    page_template_map: dict[int, str],
    underlays: list | None = None,
):
    """
    Overlays the rendered document pages onto their page template backgrounds and
    saves the result to 'destination_path'.

    'pdf_background_streams' maps a page template name to its (form-filled) PDF
    background stream, or None when that template has no background.

    'page_template_map' maps a 0-based page index to the name of the page template
    that rendered it, so each page is overlaid onto the correct template background.

    'underlays' (pdf_underlay.Underlay, placed by the drawings that have them)
    are PDF pages shown between the background and the page's content.

    If a template's background PDF has multiple pages, each document page rendered
    with that template is overlaid onto the background page at the same absolute
    document index; document pages beyond the background's page count receive no
    background.
    """
    page_dims = context['doctemplate']['ymprint'].page_dims
    page_width, page_height = page_dims

    background_docs = {
        name: (mu.open(stream=data) if data is not None else None)
        for name, data in pdf_background_streams.items()
    }

    by_page: dict[int, list] = {}
    for u in underlays or []:
        by_page.setdefault(u.page_index, []).append(u)
    underlay_docs: dict = {}

    document = mu.open(stream=document_path)
    output = mu.open()
    for i in range(document.page_count):
        document_page = document.load_page(i)
        document_page.wrap_contents()
        out_page = output.new_page(width=page_width, height=page_height)

        template_name = page_template_map.get(i)
        background = background_docs.get(template_name)
        if background is not None:
            if background.page_count == 1:
                background_page_num = 0
            elif i < background.page_count:
                background_page_num = i
            else:
                background_page_num = None
            if background_page_num is not None:
                background_page = background.load_page(background_page_num)
                background_page.wrap_contents()
                out_page.show_pdf_page(background_page.rect, background, pno=background_page_num)

        if i in by_page:
            from ..pdf_underlay import place_underlays

            height = document_page.rect.height
            place_underlays(out_page, [
                replace(u, rect=(u.rect[0], height - u.rect[3], u.rect[2], height - u.rect[1])) for u in by_page[i]
            ], underlay_docs)

        out_page.show_pdf_page(document_page.rect, document, pno=i)

    copy_links(document, output)
    copy_outline(document, output)

    if isinstance(destination_path, io.BytesIO):
        output.save(destination_path)
        return
    # Write beside the destination and swap it in, so a locked destination fails
    # cleanly (and can be retried) instead of partway through the write.
    destination_path = pathlib.Path(destination_path)
    staged = staging_path(destination_path)
    output.save(str(staged))
    replace_destination(staged, destination_path)


def copy_outline(source: mu.Document, output: mu.Document) -> None:
    """
    Copies the outline (bookmarks) of 'source' to 'output', whose pages match.

    Like links, the outline is lost when pages are re-created with show_pdf_page.
    Each entry keeps its target page and position.
    """
    toc = source.get_toc(simple=False)
    if toc:
        output.set_toc(toc)


def copy_links(source: mu.Document, output: mu.Document) -> None:
    """
    Adds the links of each page of 'source' to the same page of 'output'.

    show_pdf_page copies a page's drawing but not its link annotations, so without
    this every link (markdown links in text, linked images) is lost. It runs once
    every output page exists, because a link can point to a later page.

    Links within the document are re-created with insert_link, since the pages
    they point to are new objects. Links out of the document (web pages, files)
    keep their action exactly as written: pymupdf's get_links percent-encodes file
    names, so re-creating them would turn "a b.mp4" into "a%20b.mp4".
    """
    for i in range(source.page_count):
        out_page = output[i]
        for link in source[i].get_links():
            action = None
            if link["kind"] not in (mu.LINK_GOTO, mu.LINK_NAMED) and link.get("xref"):
                action = _external_action(source, link["xref"])
            # 'xref' and 'id' identify the annotation in the source document.
            plain = {k: v for k, v in link.items() if k not in ("xref", "id")}
            if action is None:
                out_page.insert_link(plain)
                continue
            out_page.insert_link({"kind": mu.LINK_URI, "from": plain["from"], "uri": "about:blank"})
            # The link just added is the page's last annotation.
            new_xref = out_page.annot_xrefs()[-1][0]
            output.xref_set_key(new_xref, "A", action)


def _external_action(doc: mu.Document, annot_xref: int) -> str | None:
    """
    The action of a link annotation, as PDF source, or None when it refers to
    other objects in 'doc' (which wouldn't exist in another document).
    """
    kind, value = doc.xref_get_key(annot_xref, "A")
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    elif kind != "dict":
        return None
    if re.search(r"\b\d+ \d+ R\b", value):
        return None
    return value


def fill_forms_and_bake(vars: dict, pdf_backgrounds: dict[str, io.BytesIO | None]) -> dict[str, io.BytesIO | None]:
    """
    For each background stream, populates any PDF form fields whose name matches a
    document variable, then flattens ("bakes") the fields into the page content.
    Returns a dict with the same keys, mapping to the baked stream (or None).
    """
    out_docs: dict[str, io.BytesIO | None] = {}
    for name, data in pdf_backgrounds.items():
        if data is None:
            out_docs[name] = None
            continue

        doc = mu.open(stream=data)
        for page in doc.pages():
            widget = page.first_widget
            while widget is not None:
                field_name = widget.field_name
                widget_value = vars.get(field_name, None)
                if widget_value is not None:
                    widget.field_value = str(widget_value)
                    widget.update()
                widget = widget.next

        doc.bake()
        doc_data = io.BytesIO()
        doc.save(filename=doc_data)
        doc_data.seek(0)
        out_docs[name] = doc_data
    return out_docs


def background_paths(context: dict) -> dict[str, pathlib.Path | None]:
    """
    Returns a dict mapping each page template name to the absolute path of its
    background PDF (or None when the template has no background). Relative
    background paths resolve against the file that declares them: the document
    (base) directory, or the config directory for `relative-to: config`;
    `relative-to: cwd` resolves against the current directory.
    """
    source_parent = pathlib.Path(context['base_dir'])

    # Backgrounds defined in a config layer were already made absolute when that
    # layer was loaded; this only resolves `relative-to: config` written in the
    # document itself, against the highest-priority config layer.
    config_layers = config_layer_paths(context['config_path'])
    if config_layers:
        config_parent = config_base_dir(config_layers[-1])
    else:
        config_parent = source_parent

    doctemplate = context['doctemplate']['ymprint']
    paths: dict[str, pathlib.Path | None] = {}
    for name, template in doctemplate.templates.items():
        background = template.background
        if background is None:
            paths[name] = None
            continue

        relative_to = background.relative_to
        if relative_to == 'config':
            background_path = config_parent / background.filepath
        elif relative_to == 'cwd':
            background_path = pathlib.Path(background.filepath)
        else:
            # `source`, or unset: a path written in the document resolves against
            # the document. (Config layers made theirs absolute when loaded.)
            background_path = source_parent / background.filepath
        paths[name] = background_path.resolve()

    return paths


def load_pdf_backgrounds(context: dict) -> dict[str, io.BytesIO | None]:
    """
    Returns a dict mapping each page template name to its background PDF as a
    BytesIO stream (or None when the template has no background), read from
    the paths background_paths() resolves. Raises BackgroundNotFoundError for
    a background that does not exist.
    """
    templates = context['doctemplate']['ymprint'].templates
    backgrounds: dict[str, io.BytesIO | None] = {}
    for name, background_path in background_paths(context).items():
        if background_path is None:
            backgrounds[name] = None
            continue
        if not background_path.is_file():
            background = templates[name].background
            raise BackgroundNotFoundError(name, background.filepath, background_path, background.relative_to)

        pdf = mu.open(background_path)
        data = io.BytesIO()
        pdf.save(data)
        data.seek(0)
        backgrounds[name] = data

    return backgrounds
