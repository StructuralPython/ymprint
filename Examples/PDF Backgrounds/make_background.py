"""
Generates background.pdf, the A4 letterhead used by report.yml.

    uv run python make_background.py

The letterhead has a title block of four PDF form fields: project_no, client, site and
fee_estimate. YMPrint fills each one from the document variable of the same name and
flattens it into the page. The firm is fictional.
"""
import pathlib

import pymupdf as mu

OUT = pathlib.Path(__file__).parent / "background.pdf"
W, H = mu.paper_size("a4")  # 595 x 842 pt
MARGIN = 54

NAVY = (14 / 255, 34 / 255, 56 / 255)
AMBER = (242 / 255, 165 / 255, 65 / 255)
MUTED = (0.45, 0.50, 0.56)
RULE = (0.80, 0.83, 0.87)

FIELDS = [  # (field name, label, share of the width)
    ("project_no", "Project no.", 0.18),
    ("client", "Client", 0.27),
    ("site", "Site", 0.33),
    ("fee_estimate", "Fee estimate", 0.22),
]


def text(page, x, y, value, size, color, font="helv", right=False):
    """Text with its baseline at y, measured from the top of the page."""
    if right:
        x -= mu.get_text_length(value, fontname=font, fontsize=size)
    page.insert_text((x, y), value, fontsize=size, fontname=font, color=color)


def logo(page, x, y, size):
    """A small mark: a navy square holding a truss panel, with an amber chord."""
    page.draw_rect(mu.Rect(x, y, x + size, y + size), color=None, fill=NAVY)
    inset = size * 0.2
    left, right = x + inset, x + size - inset
    top, bottom = y + inset, y + size - inset
    middle = (left + right) / 2
    for start, end in [((left, bottom), (middle, top)), ((middle, top), (right, bottom)),
                       ((middle, top), (middle, bottom))]:
        page.draw_line(start, end, color=(1, 1, 1), width=1.2)
    page.draw_line((left, bottom), (right, bottom), color=AMBER, width=2)


def main():
    doc = mu.open()
    page = doc.new_page(width=W, height=H)

    # A navy band across the top with an amber tab.
    page.draw_rect(mu.Rect(0, 0, W, 6), color=None, fill=NAVY)
    page.draw_rect(mu.Rect(MARGIN, 0, MARGIN + 48, 6), color=None, fill=AMBER)

    # The firm.
    logo(page, MARGIN, 30, 30)
    text(page, MARGIN + 40, 44, "Northgate Structural", 13, NAVY, font="hebo")
    text(page, MARGIN + 40, 56, "Consulting structural engineers", 8, MUTED)
    for i, line in enumerate(["410 Harbour Road, Suite 300", "Vancouver BC  V6B 1A1",
                              "northgate.example  ·  604 555 0142"]):
        text(page, W - MARGIN, 38 + i * 10, line, 7.5, MUTED, right=True)

    # The title block: four labelled cells, each holding a form field.
    top, bottom = 80, 116
    page.draw_line((MARGIN, top), (W - MARGIN, top), color=NAVY, width=1)
    page.draw_line((MARGIN, bottom), (W - MARGIN, bottom), color=RULE, width=0.75)
    x = MARGIN
    width = W - 2 * MARGIN
    for i, (name, label, share) in enumerate(FIELDS):
        cell = width * share
        if i:
            page.draw_line((x, top + 6), (x, bottom - 6), color=RULE, width=0.75)
        pad = 8 if i else 0
        text(page, x + pad, top + 12, label.upper(), 6.5, MUTED, font="hebo")
        widget = mu.Widget()
        widget.field_type = mu.PDF_WIDGET_TYPE_TEXT
        widget.field_name = name
        widget.rect = mu.Rect(x + pad - 2, top + 15, x + cell - 4, bottom - 3)
        widget.text_font = "Helv"
        widget.text_fontsize = 9.5
        widget.text_color = NAVY
        widget.border_width = 0
        widget.border_color = None
        widget.fill_color = None
        page.add_widget(widget)
        x += cell

    # The footer.
    page.draw_line((MARGIN, H - 44), (W - MARGIN, H - 44), color=RULE, width=0.75)
    text(page, MARGIN, H - 30, "Northgate Structural Ltd.  ·  A sample letterhead for the YMPrint docs",
         7, MUTED)
    text(page, W - MARGIN, H - 30, "Fee proposal", 7, NAVY, font="hebo", right=True)

    doc.set_metadata({"title": "Northgate Structural letterhead"})
    doc.save(OUT, garbage=4, deflate=True)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
