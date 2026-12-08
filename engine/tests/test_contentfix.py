"""Outlined "fake bold" text must keep its thin outline when other text on the page is edited."""

import re

import pymupdf

from footes_engine import contentfix, editing


def _doc_with_fake_bold():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Plain line that we will edit soon.", fontname="helv", fontsize=11)
    page.insert_text((40, 100), "Placeholder", fontname="helv", fontsize=11)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    page = doc[0]
    # A heading drawn the way some writers do bold: regular font, filled and outlined, thin outline,
    # with the line width set inside the text block.
    font_ref = page.get_fonts()[0][4]
    extra = f"\nq BT 0 0 0 RG /{font_ref} 11 Tf 1 0 0 1 40 160 cm 2 Tr\n0.225 w\n1 0 0 1 0 0 Tm (Heading) Tj ET Q\n"
    xref = page.get_contents()[-1]
    doc.update_stream(xref, doc.xref_stream(xref) + extra.encode())
    return doc


def _widths(page):
    return re.findall(rb"([\d.]+) w\b", page.read_contents())


def test_line_width_survives_an_edit():
    doc = _doc_with_fake_bold()
    page = doc[0]
    assert _widths(page) == [b"0.225"]
    line = next(l for l in editing._all_lines(page) if editing._line_text(l).startswith("Plain line"))
    text = editing._line_text(line)
    r = editing.replace_in_line(doc, 0, line["bbox"], text, text.replace("soon", "today"))
    assert r.applied, r.warnings
    assert [float(w) for w in _widths(doc[0])] == [0.225]


def test_hoist_leaves_ordinary_content_alone():
    assert contentfix.hoist(b"q 1 w 0 0 m 10 10 l S Q BT /F1 9 Tf (x) Tj ET") is None
    assert contentfix.hoist(b"BT (a) Tj 0.5 w (b) Tj ET") is None  # set after text was drawn
