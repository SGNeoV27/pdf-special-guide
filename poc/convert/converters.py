"""PDF to Word conversion candidates.

Each converter takes an input PDF path and an output .docx path and raises on failure.
All are free and AGPL-compatible:
  pdf2docx      MIT (built on PyMuPDF, AGPL-3.0)
  libreoffice   MPL-2.0, run as a separate program
  ocr+pdf2docx  OCRmyPDF (MPL-2.0) + Tesseract (Apache-2.0) + Ghostscript (AGPL-3.0), then pdf2docx
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf


def find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for candidate in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                      r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if Path(candidate).exists():
            return candidate
    return None


def pdf2docx_convert(pdf: Path, out: Path, font_matching: bool = True) -> None:
    from pdf2docx import Converter

    cv = Converter(str(pdf))
    try:
        cv.convert(str(out))
    finally:
        cv.close()
    if font_matching:
        from .fontmatch import match_fonts

        match_fonts(out)


def libreoffice_convert(pdf: Path, out: Path) -> None:
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("LibreOffice not installed")
    with tempfile.TemporaryDirectory() as tmp:
        # A private profile keeps parallel/headless runs from clashing with a desktop LibreOffice.
        profile = Path(tmp, "profile").as_uri()
        subprocess.run(
            [soffice, f"-env:UserInstallation={profile}", "--headless", "--infilter=writer_pdf_import",
             "--convert-to", "docx:MS Word 2007 XML", "--outdir", tmp, str(pdf)],
            check=True, capture_output=True, timeout=600,
        )
        produced = Path(tmp, pdf.stem + ".docx")
        if not produced.exists():
            raise RuntimeError("LibreOffice produced no output")
        shutil.move(produced, out)


def ocr_pdf2docx_convert(pdf: Path, out: Path) -> None:
    """Add a text layer with OCRmyPDF (skipping pages that already have text), then run pdf2docx."""
    if not shutil.which("tesseract"):
        raise RuntimeError("Tesseract not installed")
    import ocrmypdf

    with tempfile.TemporaryDirectory() as tmp:
        ocred = Path(tmp, "ocr.pdf")
        ocrmypdf.ocr(pdf, ocred, skip_text=True, deskew=True, rotate_pages=True,
                     language="eng", progress_bar=False, output_type="pdf")
        pdf2docx_convert(ocred, out)


def _rebuild_visible_text(ocred: Path, out: Path) -> None:
    """Turn OCRmyPDF output (page image + invisible text) into a text-only PDF.

    pdf2docx skips invisible text, so a plain OCR layer gives a Word file that is only pictures.
    Here every OCR span is redrawn as visible text at its original position and size, and the
    scanned image is dropped. Pages that already had real text are copied unchanged.
    """
    src = pymupdf.open(ocred)
    dst = pymupdf.open()
    for page in src:
        spans = [s for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]
                 if s["text"].strip()]
        # OCR text is drawn invisibly (alpha 0 / render mode 3) over the scanned image.
        is_ocr_page = spans and all(s.get("alpha", 255) == 0 or "GlyphLess" in s["font"] for s in spans)
        if not is_ocr_page:
            dst.insert_pdf(src, from_page=page.number, to_page=page.number)
            continue
        new = dst.new_page(width=page.rect.width, height=page.rect.height)
        for s in spans:
            size = max(4.0, min(s["size"], 72.0))
            new.insert_text(s["origin"], s["text"], fontsize=size, fontname="helv")
    dst.save(out)
    dst.close()
    src.close()


def ocr_rebuild_pdf2docx_convert(pdf: Path, out: Path) -> None:
    """OCR, redraw recognised text as real visible text, then run pdf2docx."""
    if not shutil.which("tesseract"):
        raise RuntimeError("Tesseract not installed")
    import ocrmypdf

    with tempfile.TemporaryDirectory() as tmp:
        ocred = Path(tmp, "ocr.pdf")
        rebuilt = Path(tmp, "rebuilt.pdf")
        ocrmypdf.ocr(pdf, ocred, skip_text=True, deskew=True, rotate_pages=True,
                     language="eng", progress_bar=False, output_type="pdf")
        _rebuild_visible_text(ocred, rebuilt)
        pdf2docx_convert(rebuilt, out)


def word_reflow_convert(pdf: Path, out: Path) -> None:
    r"""Microsoft Word's own PDF Reflow (Windows with Word installed only).

    Reference baseline, not a candidate: Word can't be shipped in a free app, but it shows
    what users will compare us against. Off by default (--with-word): Word shows a "Word will now
    convert your PDF" notice that automation can't dismiss, so a hidden Word can hang. To use it,
    tick "Don't show this message again" once in Word, or set the per-user registry value
    HKCU\Software\Microsoft\Office\16.0\Word\Options DisableConvertPdfWarning = 1 (DWORD).
    """
    import sys

    if sys.platform != "win32":
        raise RuntimeError("Microsoft Word reference only runs on Windows")
    import win32com.client

    before = _word_pids()
    word = win32com.client.DispatchEx("Word.Application")
    # Record the Word process we started, so the benchmark can end it if this conversion times out
    # (and never touches a Word window the user has open).
    ours = _word_pids() - before
    out.with_suffix(".wordpid").write_text(" ".join(str(p) for p in ours))
    word.Visible = False
    word.DisplayAlerts = 0
    # Word fails ("Command failed") opening PDFs from OneDrive-synced folders: work on local temp copies.
    with tempfile.TemporaryDirectory() as tmp:
        local_pdf = Path(tmp, "input.pdf")
        local_docx = Path(tmp, "output.docx")
        shutil.copy(pdf, local_pdf)
        try:
            doc = word.Documents.Open(str(local_pdf), ConfirmConversions=False, ReadOnly=True)
            doc.SaveAs2(str(local_docx), FileFormat=16)  # wdFormatDocumentDefault (.docx)
            doc.Close(False)
        finally:
            word.Quit()
        shutil.copy(local_docx, out)
    out.with_suffix(".wordpid").unlink(missing_ok=True)


def _word_pids() -> set[int]:
    """Process ids of running WINWORD.EXE instances (Windows only)."""
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq WINWORD.EXE", "/FO", "CSV", "/NH"],
                            capture_output=True, text=True)
    pids = set()
    for line in result.stdout.splitlines():
        parts = [x.strip('"') for x in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


CONVERTERS = {
    "pdf2docx": pdf2docx_convert,
    "libreoffice": libreoffice_convert,
    "ocr+pdf2docx": ocr_pdf2docx_convert,
    "ocr-rebuild+pdf2docx": ocr_rebuild_pdf2docx_convert,
    "word-reference": word_reflow_convert,
}


def main(argv: list[str] | None = None) -> int:
    """Run one converter: python -m poc.convert.converters NAME INPUT.pdf OUTPUT.docx"""
    import sys

    name, src, dst = (argv or sys.argv[1:])[:3]
    CONVERTERS[name](Path(src), Path(dst))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
