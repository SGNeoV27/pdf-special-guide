"""Find the best available font for text taken from a PDF.

Used by both proofs of concept:
  - direct editing, to write replacement text in the same font as the original
  - PDF to Word, to name a font that is actually installed so Word doesn't substitute silently

Resolution order (first match wins):
  1. base14     the PDF uses a standard font (Helvetica, Times, Courier...) that PyMuPDF has built in
  2. embedded   the PDF embeds the font with a usable character map covering every new character
  3. system     a font with the same family and style is installed on this computer
  4. metric     an installed font with the same character widths (e.g. Carlito <-> Calibri)
  5. fallback   built-in Helvetica of the right weight; always flagged, layout may shift
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

# Standard 14 fonts -> PyMuPDF built-in names (identical metrics).
BASE14 = {
    "helvetica": "helv", "helvetica-bold": "hebo", "helvetica-oblique": "heit", "helvetica-boldoblique": "hebi",
    "arialmt": "helv", "arial-boldmt": "hebo",  # often unembedded Arial: Helvetica metrics match
    "times-roman": "tiro", "times-bold": "tibo", "times-italic": "tiit", "times-bolditalic": "tibi",
    "courier": "cour", "courier-bold": "cobo", "courier-oblique": "coit", "courier-boldoblique": "cobi",
    "symbol": "symb", "zapfdingbats": "zadb",
}

# Families with the same character widths, so swapping keeps line breaks and positions.
METRIC_EQUIVALENTS = {
    "calibri": ["carlito"], "carlito": ["calibri"],
    "cambria": ["caladea"], "caladea": ["cambria"],
    "arial": ["liberation sans", "arimo", "helvetica"], "helvetica": ["arial", "liberation sans", "arimo"],
    "liberation sans": ["arial", "arimo"], "arimo": ["arial", "liberation sans"],
    "times new roman": ["liberation serif", "tinos", "times"], "times": ["times new roman", "liberation serif"],
    "liberation serif": ["times new roman", "tinos"], "tinos": ["times new roman", "liberation serif"],
    "courier new": ["liberation mono", "cousine", "courier"], "courier": ["courier new", "liberation mono"],
    "liberation mono": ["courier new", "cousine"], "cousine": ["courier new", "liberation mono"],
}

# Style suffixes, stripped only from the end of a name ("Bookman" keeps its "Book").
_STYLE_SUFFIX = re.compile(
    r"(?:[-,\s]*(?:bold|italic|oblique|regular|book|medium|semibold|light|condensed|mt|psmt|ps))+$",
    re.IGNORECASE)


@dataclass
class FontChoice:
    source: str                  # base14 | embedded | system | metric | fallback
    display_name: str            # name to show users / write into Word
    builtin: str | None = None   # PyMuPDF built-in name, for base14/fallback
    fontfile: str | None = None  # path to an installed font file
    fontbuffer: bytes | None = field(default=None, repr=False)  # embedded font program

    @property
    def exact(self) -> bool:
        return self.source in ("base14", "embedded", "system")

    def pymupdf_font(self) -> pymupdf.Font:
        if self.builtin:
            return pymupdf.Font(self.builtin)
        if self.fontbuffer:
            return pymupdf.Font(fontbuffer=self.fontbuffer)
        return pymupdf.Font(fontfile=self.fontfile)


def strip_subset(name: str) -> str:
    """'BAAAAA+Carlito-Regular' -> 'Carlito-Regular'"""
    return name.split("+", 1)[1] if re.match(r"^([A-Z]{6}|CIDFont)\+", name) else name


def family_of(name: str) -> str:
    """'Carlito-BoldItalic' -> 'carlito', 'TimesNewRomanPS-BoldMT' -> 'times new roman'"""
    base = strip_subset(name).split("-")[0].split(",")[0]
    base = _STYLE_SUFFIX.sub("", base)
    if " " not in base:
        base = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base)  # CamelCase -> words
    base = _STYLE_SUFFIX.sub("", base)
    return re.sub(r"\s+", " ", base).strip().lower()


def style_of(name: str, flags: int = 0) -> tuple[bool, bool]:
    """(bold, italic) from the font name and PyMuPDF span flags (bit 4 bold, bit 1 italic)."""
    lower = strip_subset(name).lower()
    bold = bool(flags & 16) or any(w in lower for w in ("bold", "black", "heavy", "semibold"))
    italic = bool(flags & 2) or "italic" in lower or "oblique" in lower
    return bold, italic


def _font_dirs() -> list[Path]:
    if sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
            # Microsoft 365 downloads fonts such as Aptos on demand into its cloud font cache.
            dirs.append(Path(local) / "Microsoft" / "FontCache" / "4" / "CloudFonts")
        return dirs
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".local/share/fonts",
            Path.home() / ".fonts"]


@lru_cache(maxsize=1)
def installed_fonts() -> dict[tuple[str, bool, bool], tuple[str, str]]:
    """Map (normalised family, bold, italic) -> (font file, family name as installed)."""
    index: dict[tuple[str, bool, bool], tuple[str, str]] = {}
    for root in _font_dirs():
        if not root.exists():
            continue
        for path in root.rglob("*"):
            # .ttc collections: PyMuPDF opens the first font in the file, which is the regular style
            # for the common cases (e.g. Cambria in cambria.ttc).
            if path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                font = pymupdf.Font(fontfile=str(path))
            except Exception:
                continue
            family = family_of(font.name)
            key = (family, bool(font.is_bold), bool(font.is_italic))
            index.setdefault(key, (str(path), _STYLE_SUFFIX.sub("", font.name).strip()))
    return index


def _covers(font: pymupdf.Font, text: str) -> bool:
    return bool(text.strip()) and all(ch.isspace() or font.has_glyph(ord(ch)) for ch in text)


def _builtin_fallback(bold: bool, italic: bool) -> str:
    return {(False, False): "helv", (True, False): "hebo", (False, True): "heit", (True, True): "hebi"}[(bold, italic)]


_GENERIC = re.compile(r"^(CIDFont\+)?(F|T|TT|C)\d+(_\d+)?$", re.IGNORECASE)


def real_name(pdf_font: str, embedded: bytes | None) -> str:
    """Font name to work with. Some writers (e.g. Microsoft Print to PDF) replace the font name with
    'CIDFont+F1'; the embedded font program usually still carries its real name ('Aptos Bold')."""
    name = strip_subset(pdf_font)
    if (_GENERIC.match(name) or _GENERIC.match(pdf_font)) and embedded:
        try:
            inner = pymupdf.Font(fontbuffer=embedded).name
            if inner and inner.lower() not in ("unknown", ""):
                return inner
        except Exception:
            pass
    return name


def resolve(pdf_font: str, flags: int = 0, text: str = "", embedded: bytes | None = None) -> FontChoice:
    """Pick the font to use for `text` that originally used `pdf_font` (name as PyMuPDF reports it)."""
    name = real_name(pdf_font, embedded)
    bold, italic = style_of(name, flags)
    key = name.lower().replace(" ", "")
    if key in BASE14:
        return FontChoice("base14", name, builtin=BASE14[key])

    if embedded:
        try:
            font = pymupdf.Font(fontbuffer=embedded)
            if text and _covers(font, text):
                return FontChoice("embedded", name, fontbuffer=embedded)
        except Exception:
            pass

    family = family_of(name)
    fonts = installed_fonts()
    hit = fonts.get((family, bold, italic))
    if hit:
        return FontChoice("system", hit[1], fontfile=hit[0])
    for alt in METRIC_EQUIVALENTS.get(family, []):
        hit = fonts.get((alt, bold, italic))
        if hit:
            return FontChoice("metric", hit[1], fontfile=hit[0])
        if alt in ("helvetica", "times", "courier"):
            builtin = BASE14[{"helvetica": "helvetica", "times": "times-roman", "courier": "courier"}[alt]]
            return FontChoice("metric", alt.title(), builtin=_style_builtin(builtin, bold, italic))
    return FontChoice("fallback", "Helvetica", builtin=_builtin_fallback(bold, italic))


def _style_builtin(base: str, bold: bool, italic: bool) -> str:
    table = {"helv": ("helv", "hebo", "heit", "hebi"), "tiro": ("tiro", "tibo", "tiit", "tibi"),
             "cour": ("cour", "cobo", "coit", "cobi")}
    return table[base][(1 if bold else 0) + (2 if italic else 0)]


def word_font_name(pdf_font: str, flags: int = 0) -> str:
    """Font family to write into a Word document: the original if installed, else a metric match."""
    family = family_of(pdf_font)
    by_family = {k[0]: v[1] for k, v in installed_fonts().items()}
    if family in by_family:
        return by_family[family]
    for alt in METRIC_EQUIVALENTS.get(family, []):
        if alt in by_family:
            return by_family[alt]
    return strip_subset(pdf_font)  # nothing better installed: keep the original name
