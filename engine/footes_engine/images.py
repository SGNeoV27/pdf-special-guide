"""Putting pictures on a page, such as a scanned or photographed signature."""

from __future__ import annotations

import os

import pymupdf

MAX_IMAGE_BYTES = 30 * 1024 * 1024
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff")


def load_picture(path: str, clear_white: bool) -> tuple[bytes, int, int]:
    """Read an image file and return PNG bytes and its size in pixels.

    With clear_white, near-white paper becomes see-through, so a signature on white paper sits on
    the page like ink. The edge is soft (light grey turns partly see-through) to keep strokes smooth.
    """
    pix = pymupdf.Pixmap(path)
    if pix.colorspace is None or pix.colorspace.n not in (1, 3):  # CMYK, indexed or mask-only
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if clear_white:
        import numpy as np
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)  # drop the existing alpha; it is rebuilt below
        n = pix.n
        data = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, n)
        darkest = data.min(axis=2).astype(np.int32)
        # 235 and above (paper) -> clear; 175 and below (ink) -> solid; in between -> partly clear.
        alpha = np.clip((235 - darkest) * 255 // 60, 0, 255).astype(np.uint8)
        pix = pymupdf.Pixmap(pix, 1)
        pix.set_alpha(alpha.tobytes())
    return pix.tobytes("png"), pix.width, pix.height


def check_path(path) -> str:
    if not isinstance(path, str) or not path:
        raise ValueError("No picture was chosen.")
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ValueError("That picture can't be found. It may have been moved or deleted.")
    if not path.lower().endswith(IMAGE_TYPES):
        raise ValueError("Choose a PNG, JPEG, BMP, GIF or TIFF picture.")
    if os.path.getsize(path) > MAX_IMAGE_BYTES:
        raise ValueError("That picture is larger than 30 MB. Use a smaller copy.")
    return path


def place(page: pymupdf.Page, box: pymupdf.Rect, png: bytes, width: int, height: int) -> pymupdf.Rect:
    """Put the picture inside `box` (MuPDF page coordinates), keeping its shape and centring it.
    Returns the rectangle actually covered."""
    box = pymupdf.Rect(box).normalize() & page.rect
    if box.is_empty or box.width < 2 or box.height < 2:
        raise ValueError("The box for the picture is too small or off the page.")
    scale = min(box.width / width, box.height / height)
    w, h = width * scale, height * scale
    x0 = box.x0 + (box.width - w) / 2
    y0 = box.y0 + (box.height - h) / 2
    rect = pymupdf.Rect(x0, y0, x0 + w, y0 + h)
    page.insert_image(rect, stream=png, keep_proportion=True, overlay=True)
    return rect


PREVIEW_MAX = 800  # pixels on the longer side; enough to see the picture on screen


def preview(png: bytes) -> tuple[str, int, int]:
    """A small PNG (base64) of the picture for showing on screen while it is placed."""
    import base64
    pix = pymupdf.Pixmap(png)
    w, h = pix.width, pix.height
    shrink = 0
    while max(pix.width, pix.height) >> shrink > PREVIEW_MAX:
        shrink += 1
    if shrink:
        pix.shrink(shrink)
    return base64.b64encode(pix.tobytes("png")).decode("ascii"), w, h


def image_at(page: pymupdf.Page, point: pymupdf.Point) -> dict | None:
    """The topmost picture on the page under a point (MuPDF coordinates), or None."""
    found = None
    page_area = abs(page.rect)
    for info in page.get_image_info(xrefs=True):
        r = pymupdf.Rect(info["bbox"])
        if abs(r & page.rect) > page_area * 0.8:
            continue  # the page itself (a scan or full-page background), never something to move
        if r.contains(point) and r.width > 2 and r.height > 2:
            found = info  # later entries are drawn on top
    return found


def picture_bytes(doc: pymupdf.Document, info: dict) -> tuple[bytes, int, int]:
    """The picture as stored in the file, with its see-through mask if it has one."""
    xref = info.get("xref") or 0
    if xref <= 0:
        raise ValueError("This picture is drawn in a way that can't be moved (it is part of the page's drawing).")
    pix = pymupdf.Pixmap(doc, xref)
    smask = doc.xref_get_key(xref, "SMask")
    if smask[0] == "xref":
        mask = pymupdf.Pixmap(doc, int(smask[1].split()[0]))
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        if pix.colorspace is None or pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pix = pymupdf.Pixmap(pix, mask)
    elif pix.colorspace is None or pix.colorspace.n not in (1, 3):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if not pix.alpha:
        # Keep JPEG photos as JPEG (smaller), everything else as PNG.
        raw = doc.extract_image(xref)
        if raw and raw.get("ext") in ("jpeg", "jpg", "png"):
            return raw["image"], pix.width, pix.height
    return pix.tobytes("png"), pix.width, pix.height


def remove(page: pymupdf.Page, info: dict) -> None:
    """Take one picture off this page only (other pages that share it are not touched)."""
    r = pymupdf.Rect(info["bbox"])
    inner = pymupdf.Rect(r.x0 + r.width * 0.25, r.y0 + r.height * 0.25, r.x1 - r.width * 0.25, r.y1 - r.height * 0.25)
    from footes_engine import contentfix
    contentfix.protect_line_styles(page)
    page.add_redact_annot(inner, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_NONE)


def stretch(page: pymupdf.Page, box: pymupdf.Rect, data: bytes) -> pymupdf.Rect:
    """Put the picture exactly into `box` (the user has already chosen its shape)."""
    box = pymupdf.Rect(box).normalize()
    if box.is_empty or box.width < 2 or box.height < 2 or not box.intersects(page.rect):
        raise ValueError("The box for the picture is too small or off the page.")
    page.insert_image(box, stream=data, keep_proportion=False, overlay=True)
    return box


# Picture files that can be opened as PDFs (what MuPDF reads). HEIC (iPhone photos) is not among them.
OPENABLE = (".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".gif", ".tif", ".tiff", ".jxr", ".wdp", ".jpx", ".jp2",
            ".pnm", ".pgm", ".ppm", ".pbm", ".pam", ".psd", ".webp")
A4 = (595.28, 841.89)


def is_picture(path: str) -> bool:
    return isinstance(path, str) and path.lower().endswith(OPENABLE)


def pictures_to_pdf(paths: list[str]) -> pymupdf.Document:
    """One A4 page per picture (per frame for multi-page TIFFs), portrait or landscape to suit the
    picture, which fills the page keeping its shape. Photos keep their camera orientation, and
    JPEGs are kept as they are (no loss of quality)."""
    out = pymupdf.open()
    for path in paths:
        if path.lower().endswith((".heic", ".heif")):
            raise ValueError(f"{os.path.basename(path)} is an iPhone HEIC photo, which can't be read. "
                             "Save it as JPEG first (on the iPhone: Settings > Camera > Formats > Most Compatible).")
        if os.path.getsize(path) > MAX_IMAGE_BYTES * 4:
            raise ValueError(f"{os.path.basename(path)} is larger than 120 MB.")
        try:
            pic = pymupdf.open(path)
        except Exception:
            raise ValueError(f"{os.path.basename(path)} couldn't be read as a picture.")
        try:
            if pic.is_pdf:
                raise ValueError(f"{os.path.basename(path)} is not a picture.")
            for i in range(pic.page_count):
                one = pymupdf.open("pdf", pic.convert_to_pdf(i, i))
                r = one[0].rect
                w, h = A4 if r.height >= r.width else (A4[1], A4[0])
                page = out.new_page(width=w, height=h)
                page.show_pdf_page(page.rect, one, 0, keep_proportion=True)
                one.close()
        finally:
            pic.close()
    if out.page_count == 0:
        raise ValueError("No pictures were chosen.")
    return pymupdf.open(stream=out.tobytes(garbage=3, deflate=True), filetype="pdf")
