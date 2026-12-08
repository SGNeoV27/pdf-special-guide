"""Content flowing over several pages after an edit, and page numbers on added pages."""

import pathlib

import pymupdf
import pytest

from footes_engine import editing

CORPUS = pathlib.Path(__file__).resolve().parents[2] / "poc" / "corpus" / "public"


def _first_para(page):
    lines = sorted(editing._all_lines(page), key=lambda l: l["bbox"][1])
    body = [l for l in lines if l["bbox"][1] > editing._header_bottom(page) + 1 and len(editing._line_text(l)) > 40]
    r = pymupdf.Rect(body[0]["bbox"])
    return editing.paragraph_at(page, pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))


def _words(doc):
    return " ".join(" ".join(p.get_text(sort=True).split()) for p in doc)


def _footer(page):
    return " ".join(editing._line_text(l) for l in editing._footer_lines(page)).split()


@pytest.mark.parametrize("name,added", [("lorem-4-pages.pdf", 0), ("lorem-2-pages.pdf", 1), ("financial-report.pdf", 1)])
def test_long_insert_cascades(name, added, tmp_path):
    doc = pymupdf.open(CORPUS / name)
    pages_before = doc.page_count
    last_words = doc[-1].get_text().split()[-30:-5]
    para = _first_para(doc[0])
    extra = " ".join(["Added sentence number %d makes the paragraph much longer than before." % i
                      for i in range(32)])
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], para["text"] + "\n" + extra)
    assert r.status == "reflowed", r.warnings
    note = " ".join(r.warnings)
    assert "flowed on to" in note, note
    assert doc.page_count == pages_before + added, note
    if added:
        assert "Page numbers in the footer were updated" in note, note
    # Every page shows its own number, the new last page included.
    for i, page in enumerate(doc):
        footer = _footer(page)
        assert footer[-2:] == ["Page", str(i + 1)], (i, footer)
    # Nothing from the end of the original document was lost.
    text = _words(doc)
    for w in last_words:
        assert w in text
    # Body content never overlaps the footer.
    for page in doc:
        ft = editing._footer_top(page)
        for line in editing._all_lines(page):
            y0, y1 = line["bbox"][1], line["bbox"][3]
            assert not (y0 < ft - 1 and y1 > ft + 1), (page.number, editing._line_text(line))
    doc.save(tmp_path / f"cascade-{name}")  # the result must also save cleanly
    doc.close()


def test_short_growth_stays_on_existing_pages():
    doc = pymupdf.open(CORPUS / "lorem-4-pages.pdf")
    para = _first_para(doc[0])
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"],
                                  para["text"] + "\nA short new paragraph that adds a couple of lines to the page.")
    assert r.status == "reflowed", r.warnings
    assert doc.page_count == 4
    doc.close()


def test_section_headings_are_not_mistaken_for_running_headers():
    doc = pymupdf.open(CORPUS / "lorem-4-pages.pdf")
    # Each page starts with "Lorem Ipsum — Section N" at the same place: that is body text.
    assert editing._header_bottom(doc[1]) < 60
    doc.close()


def test_heading_moves_with_the_content_it_introduces():
    doc = pymupdf.open(CORPUS / "financial-report.pdf")
    para = _first_para(doc[0])
    extra = " ".join("Added sentence number %d makes the paragraph much longer than before." % i for i in range(32))
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], para["text"] + "\n" + extra)
    assert r.status == "reflowed", r.warnings
    for page in doc:
        lines = sorted(editing._all_lines(page), key=lambda l: l["bbox"][1])
        body = [l for l in lines if editing._header_bottom(page) < l["bbox"][1] < editing._footer_top(page) - 1]
        assert not body[-1]["bold"] or len(editing._line_text(body[-1])) > 80, editing._line_text(body[-1])
    doc.close()


def _numbered_doc(pages=2):
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 40), "Example Ltd report", fontsize=8)
        y, k = 80, 0
        while y < 760:
            page.insert_text((60, y), "Body text line that fills the page with ordinary words, number %d." % y, fontsize=10)
            k += 1
            y += 14 if k % 4 else 26  # paragraphs of four lines
        page.insert_text((480, 815), f"Page {n + 1} of {pages}", fontsize=8)
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def test_page_x_of_y_is_renumbered_on_every_page():
    doc = _numbered_doc(2)
    para = _first_para(doc[0])
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], para["text"] + "\nA new paragraph.\nAnd another.")
    assert r.status == "reflowed", r.warnings
    assert doc.page_count == 3, r.warnings
    for i, page in enumerate(doc):
        assert _footer(page)[-4:] == ["Page", str(i + 1), "of", "3"], (i, _footer(page))
    doc.close()


def test_failure_part_way_leaves_document_unchanged(monkeypatch):
    from footes_engine import methods
    doc = pymupdf.open(CORPUS / "lorem-4-pages.pdf")
    before = doc.tobytes()
    def boom(*a, **k):
        raise editing.CascadeError("test")
    monkeypatch.setitem(methods._open_docs, "t1", doc)
    monkeypatch.setattr(editing, "replace_paragraph", boom)
    result = methods._run_edit("t1", before, lambda: editing.replace_paragraph())
    assert result.status == "overflow"
    restored = methods._open_docs["t1"]
    original = pymupdf.open(stream=before, filetype="pdf")
    assert [p.get_text() for p in restored] == [p.get_text() for p in original]
    methods._open_docs.pop("t1").close()
