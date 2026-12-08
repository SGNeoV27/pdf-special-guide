"""Regression checks for the PDF to Word candidates on representative corpus files."""

import shutil
from pathlib import Path

import pytest

from poc.convert.converters import CONVERTERS
from poc.convert.score import docx_structure, pdf_text, text_similarity

CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "public"


def test_pdf2docx_keeps_tables_and_text_editable(tmp_path):
    out = tmp_path / "report.docx"
    CONVERTERS["pdf2docx"](CORPUS / "financial-report.pdf", out)
    s = docx_structure(out)
    assert s["editable_share"] == 1.0
    assert s["tables"] >= 2
    assert text_similarity(pdf_text(CORPUS / "financial-report.pdf"), s["text"]) > 0.9


def test_pdf2docx_keeps_hyperlinks(tmp_path):
    out = tmp_path / "export.docx"
    CONVERTERS["pdf2docx"](CORPUS / "word-export.pdf", out)
    assert docx_structure(out)["hyperlinks"] >= 1


def test_plain_pdf2docx_gives_no_text_for_scans(tmp_path):
    """Documents the known gap: without OCR a scan becomes pictures only."""
    out = tmp_path / "scan.docx"
    CONVERTERS["pdf2docx"](CORPUS / "scanned.pdf", out)
    assert docx_structure(out)["text"].strip() == ""


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract not installed")
def test_ocr_rebuild_makes_scans_editable(tmp_path):
    out = tmp_path / "scan.docx"
    CONVERTERS["ocr-rebuild+pdf2docx"](CORPUS / "scanned.pdf", out)
    s = docx_structure(out)
    assert s["editable_share"] == 1.0
    assert text_similarity(pdf_text(CORPUS / "financial-report.pdf"), s["text"]) > 0.75
