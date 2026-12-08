"""The Phase 1 editing cases (poc/edit), run against the engine's own editing module,
so the app keeps every result the proof of concept reached."""

import pytest

from footes_engine import editing
from poc.edit import run_edit_tests as runner


@pytest.mark.parametrize("case", runner.CASES, ids=[c.name for c in runner.CASES])
def test_edit_case(case, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "OUT", tmp_path)
    monkeypatch.setattr(runner, "replace_text", editing.replace_text)
    monkeypatch.setattr(runner, "move_text_block", editing.move_text_block)
    row = runner.run_case(case)
    assert row["status"] == case.expect, row.get("warnings")
    if row["status"] in ("ok", "reflowed"):
        assert row["text_ok"], row
        assert row["outside_change"] < 0.001, row
