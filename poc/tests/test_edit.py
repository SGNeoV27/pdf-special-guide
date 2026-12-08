"""Every direct-editing case must end as expected, change nothing outside the edit, and keep text correct."""

import pytest

from poc.edit import run_edit_tests as runner


@pytest.mark.parametrize("case", runner.CASES, ids=[c.name for c in runner.CASES])
def test_edit_case(case, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "OUT", tmp_path)
    row = runner.run_case(case)
    assert row["status"] == case.expect, row.get("warnings")
    if row["status"] in ("ok", "reflowed"):
        assert row["text_ok"], row
        assert row["outside_change"] < 0.001, row


def test_second_edit_after_content_moved(tmp_path):
    """Content moved by a reflow must stay editable."""
    import pymupdf

    from poc.edit.text_edit import replace_text

    doc = pymupdf.open(runner.CORPUS / "word-saveas-logo-table.pdf")
    first = replace_text(doc, 0, "sed quia consequuntur",
                         "sed quia consequuntur, and this added sentence makes the paragraph one line longer so")
    assert first.status == "reflowed"
    second = replace_text(doc, 0, "Lark", "Larks")
    assert second.status == "ok"
    out = tmp_path / "two-edits.pdf"
    doc.save(out)
    text = pymupdf.open(out)[0].get_text()
    assert "Larks" in text and "line longer so" in text


def test_growing_paragraph_pushes_image_in_the_gap_below(tmp_path):
    """A paragraph growing into empty space above an image must move the image, not overlap it."""
    import pymupdf

    from poc.edit.text_edit import replace_text

    doc = pymupdf.open()
    page = doc.new_page()
    y = 100
    for line in ("First line of a short paragraph that sits above a picture.",
                 "Second line of the same paragraph, also fairly long text.",
                 "Third and last line."):
        page.insert_text((72, y), line, fontsize=11)
        y += 14
    image_rect = pymupdf.Rect(72, y + 6, 272, y + 106)  # only a small gap above the picture
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), False)
    pix.clear_with(120)
    page.insert_image(image_rect, pixmap=pix)

    result = replace_text(doc, 0, "Third and last line.",
                          "Third line, now with a lot more words so that the paragraph needs two extra "
                          "lines and would run into the picture below it if nothing moved down.")
    assert result.status == "reflowed", result.warnings
    page = doc[0]
    new_image = pymupdf.Rect(page.get_image_info()[0]["bbox"])
    text_bottom = max(l["bbox"][3] for b in page.get_text("dict")["blocks"] if b["type"] == 0
                      for l in b["lines"])
    assert new_image.y0 > image_rect.y0 + 10, "image should have moved down"
    assert text_bottom <= new_image.y0 + 0.5, "text overlaps the image"
