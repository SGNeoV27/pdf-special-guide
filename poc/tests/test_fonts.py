"""Font identification and matching (shared by editing and Word conversion)."""

import shutil
import zipfile

import pytest

from poc import fonts
from poc.convert.fontmatch import match_fonts


@pytest.mark.parametrize("name,family,bold,italic", [
    ("BAAAAA+Carlito-Regular", "carlito", False, False),
    ("TimesNewRomanPS-BoldMT", "times new roman", True, False),
    ("ArialMT", "arial", False, False),
    ("Aptos,Bold", "aptos", True, False),
    ("Calibri-BoldItalic", "calibri", True, True),
    ("Bookman-Light", "bookman", False, False),
])
def test_family_and_style(name, family, bold, italic):
    assert fonts.family_of(name) == family
    assert fonts.style_of(name) == (bold, italic)


def test_base14_is_exact():
    choice = fonts.resolve("Helvetica-Bold")
    assert choice.source == "base14" and choice.builtin == "hebo"


def test_print_to_pdf_generic_name_recovers_real_font():
    import pymupdf

    from poc.edit.run_edit_tests import CORPUS

    doc = pymupdf.open(CORPUS / "word-printtopdf-logo-table.pdf")
    xref = doc[0].get_fonts(full=True)[0][0]
    buf = doc.extract_font(xref)[3]
    assert fonts.real_name("CIDFont+F1", buf).startswith("Aptos")


def test_unknown_font_falls_back_and_says_so():
    choice = fonts.resolve("NoSuchFontAnywhere-Regular", text="abc")
    assert choice.source == "fallback" and not choice.exact


def test_word_font_matching_only_touches_font_attributes(tmp_path):
    from poc.convert.converters import pdf2docx_convert
    from poc.edit.run_edit_tests import CORPUS

    out = tmp_path / "report.docx"
    pdf2docx_convert(CORPUS / "financial-report.pdf", out, font_matching=False)
    before = zipfile.ZipFile(out).read("word/document.xml").decode()
    copy = tmp_path / "copy.docx"
    shutil.copy(out, copy)
    match_fonts(copy)
    after = zipfile.ZipFile(copy).read("word/document.xml").decode()
    assert before.count("<w:lang") == after.count("<w:lang")  # language tags untouched
    assert ('w:ascii="Helvetica"' in after) == (fonts.word_font_name("Helvetica") == "Helvetica")
