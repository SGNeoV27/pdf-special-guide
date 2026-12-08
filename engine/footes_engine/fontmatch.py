"""Make a converted Word file name fonts that are installed on this computer.

pdf2docx copies the PDF's font names (e.g. "Helvetica", "Carlito"). If a font isn't installed, Word
substitutes silently and line breaks can shift. This replaces each missing font with an installed
font that has the same character widths (see poc/fonts.py), and leaves installed fonts untouched.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from footes_engine.fonts import word_font_name

_PARTS = re.compile(r"word/(document|styles|header\d*|footer\d*|footnotes|endnotes|numbering)\.xml$")
_RFONTS = re.compile(r"<w:rFonts\b[^>]*>")
_ATTR = re.compile(r'(w:(?:ascii|hAnsi|cs|eastAsia)=")([^"]+)(")')


def match_fonts(docx_path: Path) -> dict[str, str]:
    """Rewrite font names in place. Returns {original: replacement} for fonts that changed."""
    changes: dict[str, str] = {}

    def swap(m: re.Match) -> str:
        original = m.group(2)
        if original not in changes:
            changes[original] = word_font_name(original)
        return m.group(1) + changes[original] + m.group(3)

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp, "out.docx")
        with zipfile.ZipFile(docx_path) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if _PARTS.match(item.filename):
                    text = data.decode("utf-8")
                    text = _RFONTS.sub(lambda tag: _ATTR.sub(swap, tag.group(0)), text)
                    data = text.encode("utf-8")
                zout.writestr(item, data)
        shutil.move(out, docx_path)
    return {k: v for k, v in changes.items() if k != v}
