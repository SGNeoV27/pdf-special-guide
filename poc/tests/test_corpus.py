"""Check the test corpus and its manifest agree, and each file opens as described."""

import csv
from pathlib import Path

import pymupdf
import pytest

CORPUS = Path(__file__).resolve().parents[1] / "corpus"
ROWS = list(csv.DictReader((CORPUS / "manifest.csv").open(encoding="utf-8")))


def test_manifest_matches_files():
    listed = {row["file"] for row in ROWS}
    present = {p.name for p in (CORPUS / "public").glob("*.pdf")}
    assert listed == present


@pytest.mark.parametrize("row", ROWS, ids=[r["file"] for r in ROWS])
def test_file_opens_as_described(row):
    with pymupdf.open(CORPUS / "public" / row["file"]) as doc:
        if row["category"] == "protected":
            assert doc.needs_pass
            assert doc.authenticate("open-sesame")
        assert doc.page_count > 0
        text = "".join(page.get_text() for page in doc)
        if row["category"] == "scanned":
            assert text.strip() == ""
        else:
            assert len(text) > 100
        if row["category"] == "large":
            assert doc.page_count >= 100
