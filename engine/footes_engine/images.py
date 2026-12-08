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
