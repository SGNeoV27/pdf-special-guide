"""Smoke tests: confirm the PoC toolchain installs and works on this machine (Windows included)."""

import docx
import pymupdf

def _sample_pdf(tmp_path):
    path = tmp_path / "sample.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Footes PDF Editor smoke test", fontsize=14)
    doc.save(path)
    doc.close()
    return path

def test_pymupdf_round_trip(tmp_path):
    path = _sample_pdf(tmp_path)
    with pymupdf.open(path) as doc:
        assert doc.page_count == 1
        assert "smoke test" in doc[0].get_text()

def test_pdf2docx_converts(tmp_path):
    from pdf2docx import Converter

    pdf = _sample_pdf(tmp_path)
    out = tmp_path / "sample.docx"
    cv = Converter(str(pdf))
    cv.convert(str(out))
    cv.close()
    text = "\n".join(p.text for p in docx.Document(str(out)).paragraphs)
    assert "smoke test" in text
