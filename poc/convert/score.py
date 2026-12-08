"""Score a converted .docx against its source PDF.

Metrics (all 0-1, higher is better unless noted):
  text_similarity   word-sequence similarity between source PDF text and Word text
  visual_similarity mean structural similarity (SSIM) of pages, docx rendered back to PDF
  editable_share    share of Word text in normal paragraphs/tables rather than floating text boxes
  page_delta        rendered Word pages minus source pages (0 is best)
plus counts of tables, images, hyperlinks and whether headers/footers exist.

Rendering the .docx back to PDF uses Microsoft Word when available on Windows (closest to what users
see), otherwise LibreOffice. The renderer used is recorded with each result.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pymupdf

from .converters import find_soffice

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WORD_RE = re.compile(r"[\w£$€%.,()+\-]+", re.UNICODE)


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text)]


def text_similarity(reference: str, candidate: str) -> float:
    """Order-aware word similarity (1 - normalised insert/delete distance over word sequences).

    rapidfuzz keeps this fast on long documents, where difflib can take minutes.
    """
    from rapidfuzz.distance import Indel

    return Indel.normalized_similarity(words(reference), words(candidate))


def pdf_text(pdf: Path) -> str:
    with pymupdf.open(pdf) as doc:
        return "\n".join(page.get_text() for page in doc)


def docx_structure(docx_path: Path) -> dict:
    from lxml import etree

    with zipfile.ZipFile(docx_path) as z:
        body = etree.fromstring(z.read("word/document.xml"))
        names = z.namelist()
        rels = z.read("word/_rels/document.xml.rels").decode("utf8", "ignore") if "word/_rels/document.xml.rels" in names else ""
    all_text = "".join(t.text or "" for t in body.iter(f"{W}t"))
    boxed = "".join(t.text or "" for box in body.iter(f"{W}txbxContent") for t in box.iter(f"{W}t"))
    return {
        "text": " ".join(t.text or "" for t in body.iter(f"{W}t")),
        "editable_share": 0.0 if not all_text.strip() else round(1 - len(boxed) / len(all_text), 3),
        "tables": sum(1 for _ in body.iter(f"{W}tbl")),
        "images": sum(1 for n in names if n.startswith("word/media/")),
        "hyperlinks": rels.count("/hyperlink\""),
        "has_header_footer": any(re.match(r"word/(header|footer)\d*\.xml", n) for n in names),
    }


def render_docx_to_pdf(docx_path: Path, out_dir: Path) -> tuple[Path, str]:
    if sys.platform == "win32":
        try:
            import win32com.client  # pywin32, only if Word is installed

            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            try:
                doc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=True)
                out = out_dir / (docx_path.stem + ".pdf")
                doc.ExportAsFixedFormat(str(out.resolve()), 17)  # wdExportFormatPDF
                doc.Close(False)
                return out, "word"
            finally:
                word.Quit()
        except Exception:
            pass
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("Need Microsoft Word or LibreOffice to render the .docx")
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp, "profile").as_uri()
        subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                        "--outdir", str(out_dir), str(docx_path)], check=True, capture_output=True, timeout=600)
    return out_dir / (docx_path.stem + ".pdf"), "libreoffice"


def _page_image(page: pymupdf.Page, width: int = 600) -> np.ndarray:
    zoom = width / page.rect.width
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def visual_similarity(source: Path, rendered: Path, max_pages: int = 20) -> float:
    from skimage.metrics import structural_similarity
    from skimage.transform import resize

    with pymupdf.open(source) as a, pymupdf.open(rendered) as b:
        n = min(a.page_count, max_pages)
        scores = []
        for i in range(n):
            if i >= b.page_count:
                scores.append(0.0)
                continue
            ia, ib = _page_image(a[i]), _page_image(b[i])
            ib = (resize(ib, ia.shape, preserve_range=True, anti_aliasing=True)).astype(np.uint8)
            scores.append(structural_similarity(ia, ib, data_range=255))
        return round(float(np.mean(scores)), 3) if scores else 0.0


def score(source_pdf: Path, docx_path: Path, reference_text: str, work_dir: Path) -> dict:
    structure = docx_structure(docx_path)
    rendered, renderer = render_docx_to_pdf(docx_path, work_dir)
    with pymupdf.open(source_pdf) as a, pymupdf.open(rendered) as b:
        page_delta = b.page_count - a.page_count
    ratio = text_similarity(reference_text, structure.pop("text"))
    return {
        "text_similarity": round(ratio, 3),
        "visual_similarity": visual_similarity(source_pdf, rendered),
        "page_delta": page_delta,
        "renderer": renderer,
        "rendered_pdf": rendered,
        **structure,
    }
