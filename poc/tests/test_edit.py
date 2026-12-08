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
