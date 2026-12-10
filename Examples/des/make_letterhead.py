"""
Generates project-template/_des/letterhead.pdf, the A4 design-note sheet every des note is set on.

    uv run python make_letterhead.py

The sheet has a title block of PDF form fields. YMPrint fills each one from the
document variable of the same name and flattens it into the page:

    name, number, client                  the project, mapped in each note's `_vars`
                                          (name: "{{ project.name }}")
    note_no, note_title, designer, date   the note, from its own `_vars`

The names are plain, not tied to a data source, so the sheet suits any project.

A "Ref." column down the right-hand side is left free for code clauses and
references, as on a paper calc pad. The firm is fictional.
"""
import pathlib

import pymupdf as mu

OUT = pathlib.Path(__file__).parent / "project-template" / "_des" / "letterhead.pdf"
W, H = mu.paper_size("a4")  # 595 x 842 pt
MARGIN = 42
REF_COLUMN = 62           # the width of the "Ref." column on the right
TOP, BOTTOM = 66, 128     # the title block

NAVY = (14 / 255, 34 / 255, 56 / 255)
AMBER = (242 / 255, 165 / 255, 65 / 255)
MUTED = (0.45, 0.50, 0.56)
RULE = (0.80, 0.83, 0.87)
GRID = (0.92, 0.94, 0.95)

# (field name, label, share of the width); two rows.
ROWS = [
    [("name", "Project", 0.50), ("number", "Project no.", 0.18), ("client", "Client", 0.32)],
    [("note_title", "Subject", 0.50), ("designer", "By", 0.18), ("date", "Date", 0.32)],
]


def text(page, x, y, value, size, color, font="helv", right=False):
    """Text with its baseline at y, measured from the top of the page."""
    if right:
        x -= mu.get_text_length(value, fontname=font, fontsize=size)
    page.insert_text((x, y), value, fontsize=size, fontname=font, color=color)


def field(page, name, rect, size, font="Helv", align=mu.TEXT_ALIGN_LEFT):
    widget = mu.Widget()
    widget.field_type = mu.PDF_WIDGET_TYPE_TEXT
    widget.field_name = name
    widget.rect = rect
    widget.text_font = font
    widget.text_fontsize = size
    widget.text_color = NAVY
    widget.text_format = align
    widget.border_width = 0
    widget.border_color = None
    widget.fill_color = None
    page.add_widget(widget)


def logo(page, x, y, size):
    """A navy square holding a truss panel, with an amber bottom chord."""
    page.draw_rect(mu.Rect(x, y, x + size, y + size), color=None, fill=NAVY)
    inset = size * 0.2
    left, right = x + inset, x + size - inset
    top, bottom = y + inset, y + size - inset
    middle = (left + right) / 2
    for start, end in [((left, bottom), (middle, top)), ((middle, top), (right, bottom)),
                       ((middle, top), (middle, bottom))]:
        page.draw_line(start, end, color=(1, 1, 1), width=1.1)
    page.draw_line((left, bottom), (right, bottom), color=AMBER, width=1.8)


def main():
    doc = mu.open()
    page = doc.new_page(width=W, height=H)

    page.draw_rect(mu.Rect(0, 0, W, 5), color=None, fill=NAVY)
    page.draw_rect(mu.Rect(MARGIN, 0, MARGIN + 42, 5), color=None, fill=AMBER)

    # The firm, and the note number in large type on the right.
    logo(page, MARGIN, 22, 26)
    text(page, MARGIN + 34, 35, "Northgate Structural", 12, NAVY, font="hebo")
    text(page, MARGIN + 34, 46, "Design note", 7.5, MUTED)
    text(page, W - MARGIN, 30, "NOTE", 6.5, MUTED, font="hebo", right=True)
    field(page, "note_no", mu.Rect(W - MARGIN - 50, 31, W - MARGIN + 4, 55), 17, font="HeBo",
          align=mu.TEXT_ALIGN_RIGHT)

    # The title block.
    page.draw_line((MARGIN, TOP), (W - MARGIN, TOP), color=NAVY, width=1)
    middle = (TOP + BOTTOM) / 2
    page.draw_line((MARGIN, middle), (W - MARGIN, middle), color=RULE, width=0.6)
    page.draw_line((MARGIN, BOTTOM), (W - MARGIN, BOTTOM), color=NAVY, width=0.6)
    width = W - 2 * MARGIN
    for r, row in enumerate(ROWS):
        top = TOP if r == 0 else middle
        x = MARGIN
        for i, (name, label, share) in enumerate(row):
            cell = width * share
            if i:
                page.draw_line((x, top + 4), (x, top + 27), color=RULE, width=0.6)
            pad = 6 if i else 0
            text(page, x + pad, top + 10, label.upper(), 5.8, MUTED, font="hebo")
            field(page, name, mu.Rect(x + pad - 2, top + 12, x + cell - 4, top + 29), 9.5)
            x += cell

    # The "Ref." column and a faint 5 mm grid in the working area, as on a calc pad.
    ref_x = W - MARGIN - REF_COLUMN
    text(page, ref_x + 6, BOTTOM + 12, "REF.", 5.8, MUTED, font="hebo")
    page.draw_line((ref_x, BOTTOM), (ref_x, H - 44), color=RULE, width=0.6)
    step = 72 / 25.4 * 5
    y = BOTTOM + step
    while y < H - 44:
        page.draw_line((MARGIN, y), (ref_x, y), color=GRID, width=0.3)
        y += step

    # The footer.
    page.draw_line((MARGIN, H - 44), (W - MARGIN, H - 44), color=NAVY, width=0.6)
    text(page, MARGIN, H - 31, "Northgate Structural Ltd.  ·  410 Harbour Road, Vancouver", 6.5, MUTED)
    text(page, W - MARGIN, H - 31, "Made with des on ymprint", 6.5, MUTED, right=True)

    doc.set_metadata({"title": "Northgate Structural design note"})
    doc.save(OUT, garbage=4, deflate=True)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
