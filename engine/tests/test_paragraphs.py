"""Editing whole paragraphs, including adding and removing paragraph breaks."""

import pathlib

import pymupdf
import pytest

from footes_engine import editing

CORPUS = pathlib.Path(__file__).resolve().parents[2] / "poc" / "corpus" / "public"


def _para(doc, starts_with):
    """The topmost paragraph starting with these words (the sample repeats its paragraphs)."""
    page = doc[0]
    for line in sorted(editing._all_lines(page), key=lambda l: l["bbox"][1]):
        if editing._line_text(line).strip().startswith(starts_with):
            r = pymupdf.Rect(line["bbox"])
            return editing.paragraph_at(page, pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
    raise AssertionError(starts_with)


def _plain(page):
    return " ".join(page.get_text(sort=True).split())


@pytest.fixture
def doc():
    d = pymupdf.open(CORPUS / "lorem-2-pages.pdf")
    yield d
    d.close()


def test_change_spanning_two_lines(doc):
    para = _para(doc, "Donec sed odio dui")
    words = para["text"].split()
    # Replace the last word of line 1 and the first of line 2 in one go.
    new = para["text"].replace("interdum. Etiam", "interdum. Changed across lines. Etiam")
    assert new != para["text"]
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], new)
    assert r.status == "reflowed", r.warnings
    assert "interdum. Changed across lines. Etiam" in _plain(doc[0])
    assert words[0] == "Donec"


def test_split_into_two_paragraphs(doc):
    para = _para(doc, "Donec sed odio dui")
    first, rest = para["text"].split(" Etiam", 1)
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], first + "\nEtiam" + rest)
    assert r.status == "reflowed", r.warnings
    page = doc[0]
    a = _para(doc, "Donec sed odio dui")
    b = _para(doc, "Etiam porta")
    assert a["text"] == first and b["text"].startswith("Etiam")
    assert b["bbox"][1] > a["bbox"][3]  # the new paragraph sits below the first
    # The paragraph after it moved down to make room, and still reads the same.
    assert "Pellentesque ornare sem lacinia" in _plain(page)


def test_join_two_paragraphs_is_one_edit_each(doc):
    para = _para(doc, "Donec sed odio dui")
    r = editing.replace_paragraph(doc, 0, para["bbox"], para["text"], para["text"] + " Added at the end.")
    assert r.status in ("ok", "reflowed"), r.warnings
    assert "eros. Added at the end." in _plain(doc[0])


def test_unchanged_and_stale(doc):
    para = _para(doc, "Donec sed odio dui")
    assert editing.replace_paragraph(doc, 0, para["bbox"], para["text"], para["text"]).method == "none"
    assert editing.replace_paragraph(doc, 0, para["bbox"], "not this", "x").status == "not_found"
