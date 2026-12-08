"""Generate the test PDFs the supplied samples don't cover.

The supplied samples are all text-only and use non-embedded standard fonts. This script adds:
  - word-export.pdf     Word-style document with embedded fonts, logo, table, header/footer,
                        page numbers, bullets and a hyperlink (built with python-docx, converted
                        by LibreOffice so fonts are embedded the way real exports are)
  - scanned.pdf         image-only "scan" of financial-report.pdf (skewed, grey, noisy)
  - protected.pdf       AES-256 encrypted copy of lorem-4-pages.pdf (passwords in manifest.csv)
  - large-160-pages.pdf long document built from the lorem samples

Outputs are committed, so this only needs re-running to change the corpus.
Requires: pymupdf, python-docx, pillow, and LibreOffice (`soffice`) on PATH for word-export.pdf.

Usage: python poc/corpus/generate_gap_samples.py
"""

from __future__ import annotations

import io
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
import pymupdf
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PUBLIC = Path(__file__).resolve().parent / "public"
USER_PASSWORD = "open-sesame"
OWNER_PASSWORD = "owner-secret"


def _logo_png() -> bytes:
    img = Image.new("RGB", (360, 120), "white")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 112, 112), radius=18, fill=(23, 54, 93))
    d.polygon([(60, 24), (92, 96), (60, 78), (28, 96)], fill=(110, 190, 200))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    d.text((128, 38), "MERIDIAN", fill=(23, 54, 93), font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _add_hyperlink(paragraph, url: str, text: str) -> None:
    r_id = paragraph.part.relate_to(
        url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True
    )
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F5FBF")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.extend([color, underline])
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _add_page_number(paragraph) -> None:
    paragraph.add_run("Page ")
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        run = paragraph.add_run()
        if kind:
            fld = OxmlElement("w:fldChar")
            fld.set(qn("w:fldCharType"), kind)
            run._r.append(fld)
        else:
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = text
            run._r.append(instr)


def make_word_export(out: Path) -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("skip word-export.pdf: LibreOffice not found")
        return
    doc = docx.Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Carlito"  # metric-compatible with Calibri
    normal.font.size = Pt(11)
    for name in ("Heading 1", "Heading 2"):
        doc.styles[name].font.name = "Caladea"  # metric-compatible with Cambria
        rfonts = doc.styles[name].element.rPr.rFonts
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rfonts.attrib.pop(qn(attr), None)  # theme fonts would override the explicit font
        doc.styles[name].font.color.rgb = RGBColor(0x17, 0x36, 0x5D)

    section = doc.sections[0]
    section.left_margin = section.right_margin = Cm(2.2)
    header = section.header.paragraphs[0]
    header.add_run().add_picture(io.BytesIO(_logo_png()), width=Cm(4))
    header.add_run("\tMeridian Advisory Ltd · Annual Client Review").font.size = Pt(9)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _add_page_number(footer)

    doc.add_heading("Annual Client Review 2026", level=1)
    p = doc.add_paragraph("Prepared for a fictional client. This document exists to test PDF to Word conversion "
                          "and direct text editing. All names and figures are invented.")
    p.paragraph_format.space_after = Pt(10)
    rnd = random.Random(7)
    words = ("portfolio allocation income growth review objective pension savings risk tolerance "
             "contribution drawdown inflation scenario planning cash reserve horizon").split()
    for section_no in range(1, 7):
        doc.add_heading(f"{section_no}. Section heading {section_no}", level=2)
        for _ in range(3):
            sentence_count = rnd.randint(4, 7)
            text = " ".join(
                " ".join(rnd.choice(words) for _ in range(rnd.randint(8, 14))).capitalize() + "."
                for _ in range(sentence_count)
            )
            para = doc.add_paragraph(text)
            para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if section_no == 2:
            for item in ("Retirement income target agreed", "Emergency fund kept at six months",
                         "Annual allowance used in full"):
                doc.add_paragraph(item, style="List Bullet")
        if section_no == 3:
            table = doc.add_table(rows=1, cols=4)
            table.style = "Light Grid Accent 1"
            for cell, label in zip(table.rows[0].cells, ("Holding", "Value (£)", "Weight", "Change")):
                cell.text = label
            for row in (("Global equity fund", "142,350", "48%", "+6.1%"),
                        ("UK gilts", "58,900", "20%", "-1.2%"),
                        ("Corporate bonds", "47,120", "16%", "+2.4%"),
                        ("Cash", "47,630", "16%", "+4.0%")):
                cells = table.add_row().cells
                for cell, value in zip(cells, row):
                    cell.text = value
        if section_no == 4:
            para = doc.add_paragraph("Further reading: ")
            _add_hyperlink(para, "https://www.moneyhelper.org.uk/", "MoneyHelper guidance")
            para.add_run(". Bold, ")
            para.add_run("italic").italic = True
            para.add_run(" and ")
            para.add_run("coloured").font.color.rgb = RGBColor(0xC0, 0x39, 0x2B)
            para.add_run(" text test font-style preservation.")

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "word-export.docx"
        doc.save(src)
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)],
                       check=True, capture_output=True, timeout=180)
        shutil.copy(Path(tmp) / "word-export.pdf", out)
    print("wrote", out.name)


def make_scanned(src: Path, out: Path) -> None:
    rnd = random.Random(42)
    result = pymupdf.open()
    with pymupdf.open(src) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
            img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            img = img.rotate(rnd.uniform(-1.6, 1.6), expand=False, fillcolor=245, resample=Image.BICUBIC)
            img = img.filter(ImageFilter.GaussianBlur(0.6))
            px = img.load()
            for _ in range(img.width * img.height // 400):  # speckle noise
                x, y = rnd.randrange(img.width), rnd.randrange(img.height)
                px[x, y] = rnd.choice((40, 200))
            img = img.point(lambda v: min(255, int(v * 0.92 + 14)))  # faded contrast
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=70)
            new = result.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, stream=buf.getvalue())
    result.save(out, garbage=3, deflate=True)
    print("wrote", out.name)


def make_protected(src: Path, out: Path) -> None:
    with pymupdf.open(src) as doc:
        perms = pymupdf.PDF_PERM_ACCESSIBILITY  # no print, copy or modify
        doc.save(out, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                 user_pw=USER_PASSWORD, owner_pw=OWNER_PASSWORD, permissions=perms)
    print("wrote", out.name)


def make_large(out: Path, target_pages: int = 160) -> None:
    sources = [PUBLIC / f"lorem-{n}-pages.pdf" for n in (12, 8, 6, 4, 2)]
    result = pymupdf.open()
    while result.page_count < target_pages:
        for path in sources:
            with pymupdf.open(path) as doc:
                result.insert_pdf(doc)
            if result.page_count >= target_pages:
                break
    result.select(range(target_pages))
    result.save(out, garbage=3, deflate=True)
    print("wrote", out.name)


def main() -> int:
    make_word_export(PUBLIC / "word-export.pdf")
    make_scanned(PUBLIC / "financial-report.pdf", PUBLIC / "scanned.pdf")
    make_protected(PUBLIC / "lorem-4-pages.pdf", PUBLIC / "protected.pdf")
    make_large(PUBLIC / "large-160-pages.pdf")
    return 0


if __name__ == "__main__":
    sys.exit(main())
