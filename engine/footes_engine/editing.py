"""Direct editing of existing PDF text (from the Phase 1 proof of concept, poc/edit).

How it works: PDFs have no paragraphs, only positioned glyphs. To edit, we
  1. find the line (or paragraph) holding the text, with each run's font, size, colour and position
  2. remove exactly those glyphs (a text-only redaction: images and drawings are untouched)
  3. write the new text back at the same baseline, in the same font where possible (poc/fonts.py),
     keeping alignment (left, right, centre, justified) and the paragraph's line spacing
  4. if the text no longer fits its line, re-wrap the whole paragraph inside its original box;
     if the paragraph would grow into the content below, refuse and say so

Not done here (and reported, never faked): text inside scanned images, text spanning several
paragraphs, pushing following paragraphs down, reusing glyphs from subset fonts that lack a
character map (we switch to the same font installed on the PC, or a metric match).
"""

from __future__ import annotations

import re
import statistics
import sys
from dataclasses import dataclass, field

import pymupdf

from footes_engine import contentfix, fonts

_HELV = pymupdf.Font("helv")
TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_MEDIABOX_CLIP


@dataclass
class EditResult:
    status: str                          # ok | reflowed | overflow | not_found | no_text_layer | permission_denied
    method: str = ""                     # line | paragraph | move
    fonts_used: list[str] = field(default_factory=list)   # "Carlito (system)" etc.
    warnings: list[str] = field(default_factory=list)
    region: pymupdf.Rect | None = None   # area that was rewritten
    old_origin: tuple[float, float] | None = None
    new_origin: tuple[float, float] | None = None

    @property
    def applied(self) -> bool:
        return self.status in ("ok", "reflowed")


# ---------------------------------------------------------------- reading the page

def has_text_layer(page: pymupdf.Page) -> bool:
    return bool(page.get_text().strip())


def check_can_edit(doc: pymupdf.Document) -> str | None:
    """Return a reason editing is not allowed, or None. Never bypasses protection."""
    if doc.is_encrypted:  # stays True until a correct password has been given
        return "The document is password protected. Open it with its password first."
    if not (doc.permissions & pymupdf.PDF_PERM_MODIFY):
        return "The document's permissions do not allow editing. The owner password is needed."
    return None


def _blocks(page: pymupdf.Page) -> list[dict]:
    return [b for b in page.get_text("dict", flags=TEXT_FLAGS)["blocks"] if b["type"] == 0]


def _line_text(line: dict) -> str:
    return "".join(s["text"] for s in line["spans"])


def _embedded_fonts(page: pymupdf.Page) -> dict[str, bytes]:
    """Map font name (without subset prefix) -> embedded font program, where one exists."""
    out = {}
    for xref, ext, _type, basefont, *_ in page.get_fonts(full=True):
        if ext in ("n/a", "") or not xref:
            continue
        try:
            buf = page.parent.extract_font(xref)[3]
        except Exception:
            continue
        if buf:
            out[fonts.strip_subset(basefont)] = buf
    return out


def _all_lines(page: pymupdf.Page) -> list[dict]:
    lines = [l for b in _blocks(page) for l in b["lines"] if _line_text(l).strip()]
    for l in lines:
        l["size"] = max(s["size"] for s in l["spans"])
        l["base"] = l["spans"][0]["origin"][1]
        l["bold"] = sum(len(s["text"]) for s in l["spans"] if fonts.style_of(s["font"], s["flags"])[0]) > \
            sum(len(s["text"]) for s in l["spans"]) / 2
    return lines


def _paragraph(lines: list[dict], target: dict) -> dict:
    """Group the lines around `target` into its paragraph.

    PDFs don't store paragraphs, and PDF writers split them differently (one block per line, or one
    block per page), so we rebuild them: same size and weight, regular line pitch, overlapping
    columns, aligned left edges (first line may be indented), and a short line ends a paragraph.
    """
    def similar(a: dict, b: dict) -> bool:
        return abs(a["size"] - b["size"]) < 0.3 and a["bold"] == b["bold"] and \
            min(a["bbox"][2], b["bbox"][2]) - max(a["bbox"][0], b["bbox"][0]) > 0.5 * min(
                a["bbox"][2] - a["bbox"][0], b["bbox"][2] - b["bbox"][0])

    column = sorted([l for l in lines if similar(l, target) or l is target], key=lambda l: l["base"])
    i = next(k for k, l in enumerate(column) if l is target)
    size = target["size"]

    def joined(upper: dict, lower: dict, pitch: float | None) -> bool:
        gap = lower["base"] - upper["base"]
        if not 0.9 * size <= gap <= 1.7 * size:
            return False
        if pitch is not None and abs(gap - pitch) > 0.15 * size:
            return False
        return True

    para = [target]
    pitch = None
    k = i
    while k > 0 and joined(column[k - 1], column[k], pitch):  # extend upwards
        pitch = column[k]["base"] - column[k - 1]["base"]
        para.insert(0, column[k - 1])
        k -= 1
    k = i
    while k + 1 < len(column) and joined(column[k], column[k + 1], pitch):  # extend downwards
        pitch = column[k + 1]["base"] - column[k]["base"]
        para.append(column[k + 1])
        k += 1
    # A line ends a paragraph if the next line's first word would have fitted on it.
    right = max(l["bbox"][2] for l in para)
    start, end = 0, len(para)
    for n, l in enumerate(para[:-1]):
        text = _line_text(l)
        char_w = (l["bbox"][2] - l["bbox"][0]) / max(1, len(text))
        next_word = _line_text(para[n + 1]).strip().split(" ")[0] + " "
        # Conservative width estimate: words are wider than the line's average character.
        estimate = max(_HELV.text_length(next_word, fontsize=l["size"]), char_w * len(next_word) * 1.2)
        if right - l["bbox"][2] > estimate:
            if n < para.index(target):
                start = n + 1
            elif end == len(para):
                end = n + 1
    para = para[start:end]
    # Left edges of following lines must agree (first line may be indented).
    if len(para) > 2:
        left = statistics.median(l["bbox"][0] for l in para[1:])
        para = [para[0]] + [l for l in para[1:] if abs(l["bbox"][0] - left) < 2] if target in para else para
    xs0 = [l["bbox"][0] for l in para]
    return {"lines": para, "bbox": (min(xs0), min(l["bbox"][1] for l in para), max(l["bbox"][2] for l in para),
                                    max(l["bbox"][3] for l in para))}


def _find(page: pymupdf.Page, needle: str, occurrence: int = 0):
    """Locate the n-th occurrence of `needle` inside a single line. Returns (paragraph, line_index, offset)."""
    seen = 0
    lines = _all_lines(page)
    for line in lines:
        text = _line_text(line)
        start = text.find(needle)
        while start != -1:
            if seen == occurrence:
                para = _paragraph(lines, line)
                return para, para["lines"].index(line), start
            seen += 1
            start = text.find(needle, start + 1)
    return None


def _alignment(page: pymupdf.Page, block: dict, line: dict) -> str:
    """Guess left / right / centre / justify for a line from its neighbours."""
    lines = block["lines"]
    x1s = [l["bbox"][2] for l in lines]
    if len(lines) >= 3:
        right = max(x1s)
        full = sum(1 for x in x1s[:-1] if right - x < 1.5)
        if full >= 0.6 * (len(lines) - 1) and len(set(round(x) for x in x1s)) > 1:
            return "justify"
        return "left"
    # Single-line blocks (headings, table cells): compare with other single-line blocks in a column.
    bx0, _, bx1, _ = line["bbox"]
    same_left = same_right = same_centre = 0
    for other in _all_lines(page):
        if abs(other["base"] - line["base"]) < 0.5 and abs(other["bbox"][0] - bx0) < 0.5:
            continue  # the line itself
        ox0, _, ox1, _ = other["bbox"]
        if abs(ox0 - bx0) < 1:
            same_left += 1
        if abs(ox1 - bx1) < 1 and abs(ox0 - bx0) >= 1:
            same_right += 1
        if abs((ox0 + ox1) / 2 - (bx0 + bx1) / 2) < 1 and abs(ox0 - bx0) >= 1:
            same_centre += 1
    if same_right >= 2 and same_right > same_left:
        return "right"
    if same_centre >= 2 and same_centre > same_left:
        return "centre"
    return "left"


# ---------------------------------------------------------------- styled runs

@dataclass
class Run:
    text: str
    span: dict
    choice: fonts.FontChoice | None = None

    @property
    def size(self) -> float:
        return self.span["size"]

    @property
    def color(self) -> tuple[float, float, float]:
        c = self.span["color"]
        return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


class FontCache:
    """Resolve and register fonts once per page; measure text with the font actually written."""

    def __init__(self, page: pymupdf.Page):
        self.page = page
        self.embedded = _embedded_fonts(page)
        self._choices: dict[tuple, fonts.FontChoice] = {}
        self._aliases: dict[int, str] = {}
        self._measure: dict[int, pymupdf.Font] = {}

    def choose(self, span: dict, text: str) -> fonts.FontChoice:
        name = fonts.strip_subset(span["font"])
        if not text.strip():
            text = ""  # spaces: use the same font as the words around them
        key = (name, span["flags"] & 18, text if name in self.embedded else "")
        if key not in self._choices:
            self._choices[key] = fonts.resolve(name, span["flags"], text, self.embedded.get(name))
        return self._choices[key]

    def alias(self, choice: fonts.FontChoice) -> str:
        if choice.builtin:
            return choice.builtin
        k = id(choice)
        if k not in self._aliases:
            alias = f"fe{len(self._aliases)}"
            if choice.fontbuffer:
                self.page.insert_font(fontname=alias, fontbuffer=choice.fontbuffer)
            else:
                self.page.insert_font(fontname=alias, fontfile=choice.fontfile)
            self._aliases[k] = alias
        return self._aliases[k]

    def width(self, choice: fonts.FontChoice, text: str, size: float) -> float:
        k = id(choice)
        if k not in self._measure:
            self._measure[k] = choice.pymupdf_font()
        return self._measure[k].text_length(text, fontsize=size)


def _apply_replacement(line: dict, offset: int, old: str, new: str) -> list[Run]:
    """Split a line into styled runs with `old` (at `offset`) replaced by `new` in the run where it starts."""
    runs, pos = [], 0
    end = offset + len(old)
    for span in line["spans"]:
        text = span["text"]
        s0, s1 = pos, pos + len(text)
        pos = s1
        keep_before = text[: max(0, min(len(text), offset - s0))]
        keep_after = text[max(0, min(len(text), end - s0)):]
        if s0 <= offset < s1:  # the run where the match starts takes the new text and its style
            runs.append(Run(keep_before + new + keep_after, span))
        elif s1 <= offset or s0 >= end:
            runs.append(Run(text, span))
        else:  # span fully or partly inside the removed text
            runs.append(Run(keep_before + keep_after, span))
    if offset >= pos:  # match at the very end of the line
        runs[-1].text += new
    return [r for r in runs if r.text]


# ---------------------------------------------------------------- writing

def _remove_glyphs(page: pymupdf.Page, rects: list[pymupdf.Rect]) -> None:
    contentfix.protect_line_styles(page)
    for r in rects:
        shrink = r.height * 0.2  # stay clear of the lines above and below
        page.add_redact_annot(pymupdf.Rect(r.x0 - 0.5, r.y0 + shrink, r.x1 + 0.5, r.y1 - shrink), fill=False,
                              cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def _write_runs(page: pymupdf.Page, cache: FontCache, runs: list[Run], x: float, y: float,
                extra_space: float = 0.0) -> float:
    """Write runs left to right from (x, y). `extra_space` is added after each space (justification)."""
    for run in runs:
        choice = run.choice or cache.choose(run.span, run.text)
        run.choice = choice
        alias = cache.alias(choice)
        if extra_space:
            parts = run.text.split(" ")
            for i, part in enumerate(parts):
                if part:
                    page.insert_text((x, y), part, fontname=alias, fontsize=run.size, color=run.color)
                    x += cache.width(choice, part, run.size)
                if i < len(parts) - 1:
                    x += cache.width(choice, " ", run.size) + extra_space
        else:
            page.insert_text((x, y), run.text, fontname=alias, fontsize=run.size, color=run.color)
            x += cache.width(choice, run.text, run.size)
    return x


def _runs_width(cache: FontCache, runs: list[Run]) -> float:
    total = 0.0
    for run in runs:
        run.choice = run.choice or cache.choose(run.span, run.text)
        total += cache.width(run.choice, run.text, run.size)
    return total


def _font_report(runs: list[Run]) -> list[str]:
    seen = []
    for r in runs:
        if r.choice:
            label = f"{r.choice.display_name} ({r.choice.source})"
            if label not in seen:
                seen.append(label)
    return seen


def _space_below(page: pymupdf.Page, block: dict) -> float:
    """y of the nearest content below the block in the same column: text, images, drawings
    (table borders, shading, rules), or the footer."""
    x0, _, x1, y1 = block["bbox"]
    limit = _footer_top(page)
    rects = [pymupdf.Rect(b["bbox"]) for b in page.get_text("dict", flags=TEXT_FLAGS)["blocks"]]
    rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rects += [d["rect"] for d in page.get_drawings()]
    for r in rects:
        if r.y0 > y1 + 0.5 and r.x0 < x1 and r.x1 > x0:
            limit = min(limit, r.y0)
    return limit


# ---------------------------------------------------------------- moving the rest of the page

def _neighbours(page: pymupdf.Page) -> list[pymupdf.Page]:
    doc, pno = page.parent, page.number
    return [doc[i] for i in (pno - 1, pno + 1) if 0 <= i < doc.page_count and _same_size(page, doc[i])]


_PAGE_NO_LINE = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$|\bpage\s*\d+", re.IGNORECASE)


def _signature(text: str) -> str:
    """Text to compare between pages: page numbers may differ, other text (like "Section 2") may not."""
    text = " ".join(text.split())
    return re.sub(r"\d+", "#", text) if _PAGE_NO_LINE.search(text) else text


def _running(page: pymupdf.Page, in_zone) -> list[pymupdf.Rect] | None:
    """Running header or footer items: text lines and rules in the zone that repeat at the same place
    on a neighbouring page (page numbers may differ). None when the page has no neighbour to compare."""
    others = _neighbours(page)
    if not others:
        return None
    def items(p):
        out = [(pymupdf.Rect(l["bbox"]), _signature(_line_text(l))) for l in _all_lines(p)]
        out += [(pymupdf.Rect(d["rect"]), "\u2014rule") for d in p.get_drawings()]
        out += [(pymupdf.Rect(i["bbox"]), "\u2014image") for i in p.get_image_info()]
        return [(r, t) for r, t in out if in_zone(r)]
    mine = items(page)
    theirs = [items(o) for o in others]
    found = []
    for r, t in mine:
        for other in theirs:
            if any(t == t2 and abs(r.y0 - r2.y0) < 1.5 and abs(r.y1 - r2.y1) < 1.5 for r2, t2 in other):
                found.append(r)
                break
    return found


def _footer_top(page: pymupdf.Page) -> float:
    """Top of the footer zone (running footer / page number), which must never move."""
    h = page.rect.height
    running = _running(page, lambda r: r.y0 > h * 0.85)
    if running:
        return min(r.y0 for r in running)
    tops = [l["bbox"][1] for l in _all_lines(page) if l["bbox"][1] > h * 0.92]
    tops += [d["rect"].y0 for d in page.get_drawings() if d["rect"].y0 > h * 0.92]  # footer rules
    if running is not None:  # neighbours share no footer: only the very bottom is out of bounds
        tops = [t for t in tops if t > h * 0.95]
    return min(tops) if tops else h - 36


def _objects_below(page: pymupdf.Page, para_bbox, footer: float) -> list[pymupdf.Rect]:
    """Text lines, images and drawings that start below the paragraph and above the footer."""
    x0, _, x1, y1 = para_bbox
    rects = [pymupdf.Rect(l["bbox"]) for l in _all_lines(page)]
    rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rects += [d["rect"] for d in page.get_drawings()]
    return [r for r in rects if r.y0 >= y1 - 0.5 and r.y0 < footer - 0.5]


def _header_bottom(page: pymupdf.Page) -> float:
    """Bottom of the header zone (running header), which must never move."""
    h = page.rect.height
    running = _running(page, lambda r: r.y1 < h * 0.15)
    if running:
        return max(r.y1 for r in running)
    limit = h * 0.08
    bottoms = [l["bbox"][3] for l in _all_lines(page) if l["bbox"][3] < limit]
    bottoms += [i["bbox"][3] for i in page.get_image_info() if i["bbox"][3] < limit]
    bottoms += [d["rect"].y1 for d in page.get_drawings() if d["rect"].y1 < limit]  # header rules
    return max(bottoms) if bottoms else 36


def _body_rects(page: pymupdf.Page) -> list[pymupdf.Rect]:
    """Everything between header and footer: text lines, images and drawings."""
    top, bottom = _header_bottom(page), _footer_top(page)
    rects = [pymupdf.Rect(l["bbox"]) for l in _all_lines(page)]
    rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rects += [d["rect"] for d in page.get_drawings()]
    return [r for r in rects if r.y0 > top + 0.5 and r.y0 < bottom - 0.5]


def _union(rects: list[pymupdf.Rect]) -> pymupdf.Rect:
    out = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        out |= r
    return out


def _clear(page: pymupdf.Page, rect: pymupdf.Rect) -> None:
    contentfix.protect_line_styles(page)
    page.add_redact_annot(rect, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def _copy_zone(dst: pymupdf.Page, src_doc: pymupdf.Document, clip: pymupdf.Rect, to_y: float) -> None:
    dst.show_pdf_page(pymupdf.Rect(clip.x0, to_y, clip.x1, to_y + clip.height), src_doc, 0, clip=clip)


@dataclass
class ShiftPlan:
    problem: str | None = None
    note: str = ""
    region: pymupdf.Rect | None = None   # content below the paragraph
    cut: float | None = None             # content from here down goes to the next page
    next_page_room: bool = False         # True: next page has space; False: insert a new page


class CascadeError(Exception):
    """Content could not be moved onto a following page; the caller undoes the whole edit."""


FLOW_GAP = 12.0  # space left between content carried over and the next page's own content


def _same_size(a: pymupdf.Page, b: pymupdf.Page) -> bool:
    return abs(a.rect.width - b.rect.width) < 1 and abs(a.rect.height - b.rect.height) < 1


def _plan_shift(page: pymupdf.Page, para_bbox, dy: float) -> ShiftPlan:
    footer = _footer_top(page)
    objects = _objects_below(page, para_bbox, footer)
    if not objects or abs(dy) < 0.01:
        return ShiftPlan()
    u = _union(objects)
    region = pymupdf.Rect(min(u.x0, para_bbox[0]) - 1, para_bbox[3] + 0.25, max(u.x1, para_bbox[2]) + 1, u.y1 + 1)
    # Content that starts above the paragraph's bottom but reaches into the region (a background
    # image, a long vertical rule) can't be split cleanly.
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"])
        if r.intersects(region) and r.y0 < region.y0 - 0.5:
            return ShiftPlan("An image behind the paragraph extends into the content below; moving it isn't supported yet.")
    plan = ShiftPlan(region=region)
    if region.y1 + dy <= footer - 2:
        return plan
    # Overflow: objects that no longer fit go to the next page. Objects are never split, so the cut
    # is the top of the highest object that would cross the footer.
    plan.cut = min(r.y0 for r in objects if r.y1 + dy > footer - 2) - 0.25
    plan.cut = _keep_heading_with_next(page, plan.cut, region.y0)
    moving = pymupdf.Rect(region.x0, plan.cut, region.x1, region.y1)
    body_top = _header_bottom(page) + 1
    if moving.height > footer - 2 - body_top:
        return ShiftPlan("The content that would move to the next page is taller than a page.")
    doc = page.parent
    # Carry on into the next page when it is the same size (its own content moves down and, if
    # need be, on to the page after: the flow cascades). Otherwise a new page is inserted.
    plan.next_page_room = page.number + 1 < doc.page_count and _same_size(page, doc[page.number + 1])
    return plan


def _keep_heading_with_next(page: pymupdf.Page, cut: float, top: float) -> float:
    """If the text just above the cut is a heading, move it with the content it introduces."""
    lines = [l for l in _all_lines(page) if top - 0.5 <= l["bbox"][1] and l["bbox"][3] <= cut + 0.5]
    if not lines:
        return cut
    last = max(lines, key=lambda l: l["bbox"][3])
    sizes = [l["size"] for l in _all_lines(page)]
    body_size = statistics.median(sizes) if sizes else last["size"]
    height = last["bbox"][3] - last["bbox"][1]
    others_on_row = [l for l in lines if l is not last and abs(l["bbox"][1] - last["bbox"][1]) < 1]
    heading = (last["bold"] or last["size"] > body_size * 1.1) and len(_line_text(last)) < 80
    above = [l for l in lines if l["bbox"][3] <= last["bbox"][1] + 0.5]
    single = not above or last["bbox"][1] - max(l["bbox"][3] for l in above) > height * 0.6
    if heading and single and not others_on_row and cut - last["bbox"][3] < height * 3:
        return last["bbox"][1] - 0.25
    return cut


def shift_content_below(page: pymupdf.Page, para_bbox, dy: float, dry_run: bool = False) -> tuple[str | None, str]:
    """Move everything between the paragraph and the footer up or down by `dy` points.

    Content is copied exactly (glyphs, fonts, images and vector graphics untouched) from a snapshot
    of the page, after the original objects are removed. When content would pass the footer, the
    objects that don't fit move to the top of the next page, whose own content moves down to make
    room, and so on page after page. After the last page (or before a page of another size) a new
    page is inserted with the same header and footer, and page numbers in footers are updated.
    Returns (problem, note): problem is a reason it can't be done, note describes what was done.
    With dry_run, only checks the first page. Raises CascadeError when a later page can't take the
    content; the document is then half-changed and the caller must restore it.
    """
    plan = _plan_shift(page, para_bbox, dy)
    if plan.problem or plan.region is None or dry_run:
        return plan.problem, ""
    doc = page.parent
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 4 * doc.page_count + 1000))  # one level per page
    log: dict = {"flowed": [], "inserted": None}
    _shift(page, plan, dy, log)
    notes = []
    if log["flowed"]:
        pages = sorted(set(log["flowed"]))
        where = f"page {pages[0] + 1}" if len(pages) == 1 else f"pages {pages[0] + 1} to {pages[-1] + 1}"
        notes.append(f"Content that no longer fitted flowed on to {where}.")
    if log["inserted"] is not None:
        notes.append(f"A new page {log['inserted'] + 1} was added with the same header and footer.")
        notes.extend(renumber_pages(doc, log["inserted"]))
    return None, " ".join(notes)


def _shift(page: pymupdf.Page, plan: ShiftPlan, dy: float, log: dict) -> None:
    doc, pno = page.parent, page.number
    snapshot = pymupdf.open()
    snapshot.insert_pdf(doc, from_page=pno, to_page=pno)
    region = plan.region
    body_top = _body_top(page)  # before anything moves
    header_bottom, footer_top = _header_bottom(page), _footer_top(page)
    _clear(page, region)
    if plan.cut is None:
        page.show_pdf_page(region + (0, dy, 0, dy), snapshot, 0, clip=region)
        snapshot.close()
        return

    staying = pymupdf.Rect(region.x0, region.y0, region.x1, plan.cut)
    moving = pymupdf.Rect(region.x0, plan.cut, region.x1, region.y1)
    if staying.height > 0.5:
        page.show_pdf_page(staying + (0, dy, 0, dy), snapshot, 0, clip=staying)
    if plan.next_page_room:
        nxt = doc[pno + 1]
        top = _header_bottom(nxt) + 1
        body = _body_rects(nxt)
        if body:
            first = min(r.y0 for r in body)
            sub = _plan_shift(nxt, (moving.x0, top - 1, moving.x1, first - 0.5), moving.height + FLOW_GAP)
            if sub.problem:
                raise CascadeError(f"Page {pno + 2}: {sub.problem}")
            if sub.region is not None:
                _shift(nxt, sub, moving.height + FLOW_GAP, log)
            to_y = first
        else:
            to_y = max(top, body_top)
        nxt = doc[pno + 1]  # re-fetch: a page may have been inserted further on
        _copy_zone(nxt, snapshot, moving, to_y)
        log["flowed"].append(pno + 1)
    else:
        # The new page starts as a copy of this page as it was before the edit (so header, footer and background are real page
        # content, not a picture of it) with the body cleared.
        width, height = page.rect.width, page.rect.height
        body = pymupdf.Rect(0, header_bottom + 0.5, width, footer_top - 0.5)
        doc.insert_pdf(snapshot, from_page=0, to_page=0, start_at=pno + 1)  # the page as it was
        new = doc[pno + 1]
        _clear(new, body)
        _copy_zone(new, snapshot, moving, body_top)
        log["inserted"] = pno + 1
    snapshot.close()


# ---------------------------------------------------------------- page numbers in footers

_NUMBER = re.compile(r"\d+")
_OF_TOTAL = re.compile(r"^\s*(?:of|/)\s*(\d+)", re.IGNORECASE)


def _footer_lines(page: pymupdf.Page) -> list[dict]:
    top = _footer_top(page) - 1
    return [l for l in _all_lines(page) if l["bbox"][1] >= top]


def _number_in_footer(page: pymupdf.Page, value: int, slot: int | None = None):
    """(line, match) for the footer number equal to `value`; `slot` is the line's index among the
    footer lines when it is known."""
    lines = _footer_lines(page)
    for i, line in enumerate(lines):
        if slot is not None and i != slot:
            continue
        for m in _NUMBER.finditer(_line_text(line)):
            if int(m.group()) == value:
                return i, line, m
    return None


def _page_number_style(doc: pymupdf.Document, inserted: int):
    """Work out where the page number sits in the footer and the offset between page index and the
    printed number, from the page the new one was copied from and a neighbour. None if the footer
    shows no page number."""
    src = doc[inserted - 1]
    lines = _footer_lines(src)
    for slot, line in enumerate(lines):
        text = _line_text(line)
        for m in _NUMBER.finditer(text):
            n = int(m.group())
            offset = n - inserted  # printed number minus 1-based index of the source page
            # Confirm with a neighbour: the page before (number n-1) or the original next page,
            # now after the new one (number n+1).
            if inserted - 2 >= 0 and _number_in_footer(doc[inserted - 2], n - 1, slot):
                return slot, offset
            if inserted + 1 < doc.page_count and _number_in_footer(doc[inserted + 1], n + 1, slot):
                return slot, offset
            if doc.page_count == 2 and re.search(r"page\s*\d", text, re.IGNORECASE):
                return slot, offset
    return None


def renumber_pages(doc: pymupdf.Document, inserted: int) -> list[str]:
    """After a page was inserted at index `inserted`, update printed page numbers (and "of N" totals)
    in footers from the new page on. Returns notes for the user."""
    style = _page_number_style(doc, inserted)
    if style is None:
        return []
    slot, offset = style
    old_total = doc.page_count - 1 + offset
    failed = []
    changed = 0
    for i in range(doc.page_count):
        page = doc[i]
        lines = _footer_lines(page)
        if slot >= len(lines):
            continue
        line = lines[slot]
        text = _line_text(line)
        current = i + offset if i >= inserted else i + 1 + offset
        wanted = i + 1 + offset
        found = None
        for m in _NUMBER.finditer(text):
            if int(m.group()) == current:
                found = m
                break
        if found is None:
            continue
        new_text = text[:found.start()] + str(wanted) + text[found.end():]
        tail = _OF_TOTAL.match(text[found.end():])
        if tail and int(tail.group(1)) == old_total:
            a = found.end() + tail.start(1)
            b = found.end() + tail.end(1)
            new_text = text[:found.start()] + str(wanted) + text[found.end():a] + str(old_total + 1) + text[b:]
        if new_text == text:
            continue
        result = replace_in_line(doc, i, line["bbox"], text, new_text, push_content=False)
        if result.applied:
            changed += 1
        else:
            failed.append(i + 1)
    notes = []
    if changed:
        notes.append(f"Page numbers in the footer were updated on {changed} page{'s' if changed != 1 else ''}.")
    if failed:
        notes.append("Check the page number on page " + ", ".join(map(str, failed)) + ".")
    return notes


def _body_top(page: pymupdf.Page) -> float:
    """Where body content starts on this page (used to place content on a new page)."""
    body = _body_rects(page)
    return min(r.y0 for r in body) if body else _header_bottom(page) + 1

# ---------------------------------------------------------------- public operations

def replace_text(doc: pymupdf.Document, page_no: int, old: str, new: str, occurrence: int = 0,
                 push_content: bool = True) -> EditResult:
    """Replace `old` with `new` (empty string deletes). Keeps font, size, colour and alignment.

    If the paragraph gains or loses lines, content below it on the page moves with it
    (push_content=False keeps everything else fixed and refuses edits that would overlap)."""
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    page = doc[page_no]
    if not has_text_layer(page):
        return EditResult("no_text_layer", warnings=[
            "This page is an image (for example a scan), so it has no text to edit. "
            "Run OCR to add a text layer, or add new text on top."])
    found = _find(page, old, occurrence)
    if not found:
        return EditResult("not_found", warnings=[f"'{old}' was not found on one line of page {page_no + 1}."])
    block, li, offset = found
    return _replace_found(page, block, li, offset, old, new, push_content)


def line_at(page: pymupdf.Page, point: pymupdf.Point, lines: list[dict] | None = None) -> dict | None:
    """The text line under a point (or nearest to it, within a few points)."""
    best, best_d = None, 6.0
    for line in lines if lines is not None else _all_lines(page):
        r = pymupdf.Rect(line["bbox"])
        if r.contains(point):
            return line
        dx = max(r.x0 - point.x, 0, point.x - r.x1)
        dy = max(r.y0 - point.y, 0, point.y - r.y1)
        d = (dx * dx + dy * dy) ** 0.5
        if d < best_d:
            best, best_d = line, d
    return best


def replace_in_line(doc: pymupdf.Document, page_no: int, line_bbox, old_line: str, new_line: str,
                    push_content: bool = True) -> EditResult:
    """Change one line's text from `old_line` to `new_line` (as the user typed it).

    Only the part that differs is rewritten, so untouched words keep their exact glyphs."""
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    page = doc[page_no]
    target = pymupdf.Rect(line_bbox)
    lines = _all_lines(page)
    line = next((l for l in lines if pymupdf.Rect(l["bbox"]).intersects(target)
                 and _line_text(l) == old_line), None)
    if line is None:
        return EditResult("not_found", warnings=["That line has changed since it was selected. Click it again."])
    # Keep the common start and end; replace only the middle.
    p = 0
    while p < min(len(old_line), len(new_line)) and old_line[p] == new_line[p]:
        p += 1
    q = 0
    while q < min(len(old_line), len(new_line)) - p and old_line[-1 - q] == new_line[-1 - q]:
        q += 1
    old_mid = old_line[p:len(old_line) - q]
    new_mid = new_line[p:len(new_line) - q]
    if old_mid == new_mid:
        return EditResult("ok", "none")
    para = _paragraph(lines, line)
    return _replace_found(page, para, para["lines"].index(line), p, old_mid, new_mid, push_content)


def paragraph_at(page: pymupdf.Page, point: pymupdf.Point) -> dict | None:
    """The paragraph under a point: its lines, box and text (lines joined by single spaces)."""
    lines = _all_lines(page)
    line = line_at(page, point, lines)
    if line is None:
        return None
    para = _paragraph(lines, line)
    para["text"] = " ".join(_line_text(l).strip() for l in para["lines"])
    return para


def _para_gap(page: pymupdf.Page, para: dict, pitch: float) -> float:
    """Extra space between paragraphs in this document: from this paragraph to the next one below
    in the same style, else half a line."""
    lines = _all_lines(page)
    last = para["lines"][-1]
    below = [l for l in lines if l["base"] > last["base"] + 0.5 and abs(l["size"] - last["size"]) < 0.3
             and abs(l["bbox"][0] - para["bbox"][0]) < 20]
    if below:
        gap = min(l["base"] for l in below) - last["base"] - pitch
        if 0 < gap < 3 * pitch:
            return gap
    return pitch * 0.5


def replace_paragraph(doc: pymupdf.Document, page_no: int, para_bbox, old_text: str, new_text: str,
                      push_content: bool = True) -> EditResult:
    """Change a whole paragraph's text. A line break in `new_text` starts a new paragraph.

    Lines before the first change keep their original glyphs; untouched words keep their styles."""
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    page = doc[page_no]
    box = pymupdf.Rect(para_bbox)
    lines = _all_lines(page)
    para = None
    for l in lines:
        if pymupdf.Rect(l["bbox"]).intersects(box):
            cand = _paragraph(lines, l)
            if " ".join(_line_text(x).strip() for x in cand["lines"]) == old_text:
                para = cand
                break
    if para is None:
        return EditResult("not_found", warnings=["That paragraph has changed since it was selected. Click it again."])
    new_text = "\n".join(part.strip() for part in new_text.replace("\r", "").split("\n"))
    if not new_text.strip():
        return EditResult("not_found", warnings=["To remove a whole paragraph, delete its text line by line."])
    p = 0
    while p < min(len(old_text), len(new_text)) and old_text[p] == new_text[p]:
        p += 1
    q = 0
    while q < min(len(old_text), len(new_text)) - p and old_text[-1 - q] == new_text[-1 - q]:
        q += 1
    old_mid, new_mid = old_text[p:len(old_text) - q], new_text[p:len(new_text) - q]
    if old_mid == new_mid:
        return EditResult("ok", "none")

    # Where each line starts in the joined text.
    starts, pos = [], 0
    texts = [_line_text(l).strip() for l in para["lines"]]
    for t in texts:
        starts.append(pos)
        pos += len(t) + 1
    first = max(i for i, st in enumerate(starts) if st <= p)
    last_end = len(old_text) - q
    within_one_line = "\n" not in new_mid and last_end <= starts[first] + len(texts[first])
    if within_one_line:
        line = para["lines"][first]
        raw = _line_text(line)
        lead = len(raw) - len(raw.lstrip())
        return _replace_found(page, para, first, lead + p - starts[first], old_mid, new_mid, push_content)

    # Runs from the first changed line to the end, with the lines joined by spaces.
    spans = []
    for i in range(first, len(para["lines"])):
        line_spans = [dict(sp) for sp in para["lines"][i]["spans"]]
        line_spans[0]["text"] = line_spans[0]["text"].lstrip()
        line_spans[-1]["text"] = line_spans[-1]["text"].rstrip()
        if spans:
            spans.append({**spans[-1], "text": " "})
        spans.extend(sp for sp in line_spans if sp["text"])
    runs = _apply_replacement({"spans": spans}, p - starts[first], old_mid, new_mid)
    # Split into paragraphs at line breaks.
    paragraphs: list[list[Run]] = [[]]
    for run in runs:
        pieces = run.text.split("\n")
        for k, piece in enumerate(pieces):
            if k:
                paragraphs.append([])
            if piece:
                paragraphs[-1].append(Run(piece, run.span))
    paragraphs = [pr for pr in paragraphs if any(r.text.strip() for r in pr)]
    cache = FontCache(page)
    line = para["lines"][first]
    align = _alignment(page, para, line)
    baselines = [l["spans"][0]["origin"][1] for l in para["lines"]]
    pitch = statistics.median([b - a for a, b in zip(baselines, baselines[1:])]) if len(baselines) > 1 else \
        para["lines"][0]["size"] * 1.2
    return _reflow_paragraph(page, cache, para, first, [], align, push_content,
                             paragraphs=paragraphs, para_gap=_para_gap(page, para, pitch))


def _replace_found(page, block, li, offset, old, new, push_content) -> EditResult:
    line = block["lines"][li]
    cache = FontCache(page)
    runs = _apply_replacement(line, offset, old, new)
    align = _alignment(page, block, line)
    lx0, ly0, lx1, ly1 = line["bbox"]
    origin = line["spans"][0]["origin"]
    line_style_text: dict[tuple, str] = {}
    for run in runs:
        key = (run.span["font"], run.span["flags"] & 18)
        line_style_text[key] = line_style_text.get(key, "") + run.text
    for run in runs:
        run.choice = cache.choose(run.span, line_style_text[(run.span["font"], run.span["flags"] & 18)])
    new_width = _runs_width(cache, runs)
    # Measure the old line with the same fonts, so rounding and trailing spaces cancel out.
    old_width = _runs_width(cache, [Run(sp["text"], sp) for sp in line["spans"]])

    right_edge = max(l["bbox"][2] for l in block["lines"])
    if len(block["lines"]) == 1:
        right_edge = max(lx1, _free_right_edge(page, block))
    room = right_edge - lx1
    fits = new_width <= old_width + room + 0.5 if align in ("left", "justify") else True
    if not runs:
        fits = False  # the whole line was deleted: re-wrap the paragraph
    if fits and li < len(block["lines"]) - 1 and align in ("left", "justify"):
        # Text got shorter: if the next line's first word would now fit here, re-wrap so it moves up.
        next_spans = block["lines"][li + 1]["spans"]
        first_word = _line_text(block["lines"][li + 1]).strip().split(" ")[0]
        space_left = old_width + room - new_width
        if first_word and _runs_width(cache, [Run(" " + first_word, next_spans[0])]) <= space_left:
            fits = False

    if fits:
        _remove_glyphs(page, [pymupdf.Rect(line["bbox"])])
        extra = 0.0
        if align == "right":
            x = lx1 - new_width
        elif align == "centre":
            x = (lx0 + lx1) / 2 - new_width / 2
        else:
            x = origin[0]
            is_last = li == len(block["lines"]) - 1
            gaps = sum(r.text.count(" ") for r in runs) - (1 if runs[-1].text.endswith(" ") else 0)
            if align == "justify" and not is_last and gaps > 0 and right_edge - lx1 < 1.5:
                extra = max(0.0, (lx1 - x - _runs_width(cache, [Run(r.text.rstrip(), r.span) if r is runs[-1]
                                                               else r for r in runs])) / gaps)
        _write_runs(page, cache, runs, x, origin[1], extra)
        return EditResult("ok", "line", _font_report(runs), region=pymupdf.Rect(min(x, lx0), ly0,
                          max(x + new_width, lx1), ly1), old_origin=tuple(origin), new_origin=(x, origin[1]))

    return _reflow_paragraph(page, cache, block, li, runs, align, push_content)


def _visible_box(d: dict) -> bool:
    """A drawn border, or a fill that isn't plain white (white panels are just page background)."""
    if "s" in d.get("type", ""):
        return True
    fill = d.get("fill")
    return bool(fill) and min(fill) < 0.97


def _free_right_edge(page: pymupdf.Page, block: dict) -> float:
    """For a one-line block, how far right text may grow before hitting other content or the margin."""
    x0, y0, x1, y1 = block["bbox"]
    texts = [b for b in _blocks(page) if b is not block]
    left_margin = min([b["bbox"][0] for b in texts] + [x0])
    edge = page.rect.width - left_margin
    for b in texts:
        bx0, by0, _, by1 = b["bbox"]
        if bx0 >= x1 - 0.5 and by0 < y1 and by1 > y0:
            edge = min(edge, bx0 - 4)
    for d in page.get_drawings():
        r = d["rect"]
        if r.width < 2 and r.x0 >= x1 - 0.5 and r.y0 < y1 and r.y1 > y0:  # table cell borders
            edge = min(edge, r.x0 - 2)
        elif r.x0 <= x0 + 0.5 and r.x1 >= x1 - 0.5 and r.y0 <= y0 + 0.5 and r.y1 >= y1 - 0.5 \
                and r.width < page.rect.width * 0.98 and _visible_box(d):
            # A box or shaded panel around the text: keep the same gap on the right as on the left.
            edge = min(edge, r.x1 - max(2.0, x0 - r.x0))
    return edge


def _words(runs: list[Run]) -> list[list[Run]]:
    """Split styled runs into words (each word a list of runs, so a word can mix styles)."""
    words: list[list[Run]] = []
    current: list[Run] = []
    for run in runs:
        parts = run.text.split(" ")
        for j, part in enumerate(parts):
            if j > 0 and current:
                words.append(current)
                current = []
            if part:
                current.append(Run(part, run.span))
    if current:
        words.append(current)
    return words


def _reflow_paragraph(page: pymupdf.Page, cache: FontCache, block: dict, edited_line: int,
                      edited_runs: list[Run], align: str, push_content: bool = True,
                      paragraphs: list[list[Run]] | None = None, para_gap: float | None = None) -> EditResult:
    """Re-wrap a paragraph from `edited_line` down. With `paragraphs`, the text from that line on is
    replaced by these runs, one list per paragraph (the user added or removed paragraph breaks)."""
    lines = block["lines"]
    # Lines above the edit keep their original glyphs untouched; re-wrapping starts at the edited line.
    keep = edited_line
    if paragraphs is None:
        runs_from_keep: list[Run] = []
        for i, line in enumerate(lines):
            if i < keep:
                continue
            if runs_from_keep:
                runs_from_keep.append(Run(" ", line["spans"][0]))
            runs_from_keep.extend(edited_runs if i == edited_line else [Run(s["text"], s) for s in line["spans"]])
        paragraphs = [runs_from_keep]
    para_words = [_words(p) for p in paragraphs]
    para_words = [w for w in para_words if w] or [[]]
    words = [w for p in para_words for w in p]

    baselines = [l["spans"][0]["origin"][1] for l in lines]
    pitch = statistics.median([b - a for a, b in zip(baselines, baselines[1:])]) if len(lines) > 1 else \
        lines[0]["spans"][0]["size"] * 1.2
    first_x = lines[0]["bbox"][0]
    other_x = min((l["bbox"][0] for l in lines[1:]), default=first_x)
    right = max(l["bbox"][2] for l in lines)
    if len(lines) == 1:
        right = max(right, _free_right_edge(page, block))

    # Choose one font per style for the whole paragraph, so a word with a character missing from an
    # embedded subset doesn't end up in a different font from its neighbours.
    style_text: dict[tuple, str] = {}
    for word in words:
        for run in word:
            key = (run.span["font"], run.span["flags"] & 18)
            style_text[key] = style_text.get(key, "") + run.text
    for word in words:
        for run in word:
            run.choice = cache.choose(run.span, style_text[(run.span["font"], run.span["flags"] & 18)])

    def width(word: list[Run]) -> float:
        return _runs_width(cache, word)

    # Lay out each paragraph: (words on the line, is it a paragraph's first line, is it its last line, extra gap above)
    if para_gap is None:
        para_gap = pitch * 0.5
    wrapped: list[list[list[Run]]] = []
    starts: list[bool] = []
    ends: list[bool] = []
    gaps_above: list[float] = []
    for pi, pwords in enumerate(para_words):
        current, used = [], 0.0
        first_in_para = True
        for word in pwords:
            left = first_x if first_in_para and (keep == 0 or pi > 0) else other_x
            w = width(word)
            space = cache.width(cache.choose(word[0].span, " "), " ", word[0].size) if current else 0.0
            if current and left + used + space + w > right + 0.5:
                wrapped.append(current)
                starts.append(first_in_para)
                ends.append(False)
                gaps_above.append(para_gap if first_in_para and pi > 0 else 0.0)
                first_in_para = False
                current, used = [word], w
            else:
                current.append(word)
                used += space + w
        wrapped.append(current)
        starts.append(first_in_para)
        ends.append(True)
        gaps_above.append(para_gap if first_in_para and pi > 0 else 0.0)

    first_base = baselines[keep]
    line_y: list[float] = []
    y = first_base
    for i in range(len(wrapped)):
        if i:
            y += pitch + gaps_above[i]
        line_y.append(y)
    last_base = line_y[-1]
    descent = lines[-1]["bbox"][3] - baselines[-1]
    limit = _space_below(page, block)
    region = pymupdf.Rect(min(first_x, other_x), lines[keep]["bbox"][1], right,
                          max(block["bbox"][3], last_base + descent))
    warnings = []
    dy = (last_base - first_base) - (baselines[-1] - baselines[keep])
    removed = False
    grows_into_content = dy > 0 and last_base + descent > limit - 0.5
    if grows_into_content or (dy < 0 and push_content):
        if not push_content:
            return EditResult("overflow", "paragraph", region=region, warnings=[
                f"The paragraph now needs {keep + len(wrapped)} lines instead of {len(lines)} and would overlap "
                "the content below."])
        if dy > 0 and block["bbox"][3] + dy > _footer_top(page) - 2:
            return EditResult("overflow", "paragraph", region=region, warnings=[
                "The edited paragraph would no longer fit on this page. Splitting one paragraph across two pages isn't supported yet."])
        problem, _ = shift_content_below(page, block["bbox"], dy, dry_run=True)  # check before changing anything
        if problem:
            return EditResult("overflow", "paragraph", region=region, warnings=[
                f"The paragraph now needs {keep + len(wrapped)} lines instead of {len(lines)}. " + problem])
        # Remove the paragraph first, so content moving up can't be caught by its removal.
        _remove_glyphs(page, [pymupdf.Rect(l["bbox"]) for l in lines[keep:]])
        removed = True
        doc, pno = page.parent, page.number
        _, note = shift_content_below(page, block["bbox"], dy)
        page = doc[pno]  # re-fetch: a page may have been inserted
        cache.page = page
        warnings.append(f"Content below moved {'down' if dy > 0 else 'up'} {abs(dy):.1f} pt.")
        if note:
            warnings.append(note)
        region = region | pymupdf.Rect(region.x0, region.y1, region.x1, page.rect.height)

    if not removed:
        _remove_glyphs(page, [pymupdf.Rect(l["bbox"]) for l in lines[keep:]])
    all_runs: list[Run] = []
    for i, line_words in enumerate(wrapped):
        y = line_y[i]
        x = first_x if starts[i] and (keep == 0 or i > 0) else other_x
        line_runs: list[Run] = []
        for k, word in enumerate(line_words):
            if k:
                line_runs.append(Run(" ", word[0].span, word[0].choice))
            line_runs.extend(word)
        natural = _runs_width(cache, line_runs)
        gaps = len(line_words) - 1
        extra = 0.0
        if align == "justify" and not ends[i] and gaps:
            extra = (right - x - natural) / gaps
        elif align == "right":
            x = right - natural
        elif align == "centre":
            x = (x + right) / 2 - natural / 2
        _write_runs(page, cache, line_runs, x, y, extra)
        all_runs.extend(line_runs)
    if keep + len(wrapped) < len(lines) and not push_content:
        warnings.append("The paragraph is shorter now; content below has not moved up.")
    start_x = first_x if keep == 0 else other_x
    return EditResult("reflowed", "paragraph", _font_report(all_runs), warnings, region,
                      old_origin=tuple(lines[keep]["spans"][0]["origin"]), new_origin=(start_x, first_base))


def move_text_block(doc: pymupdf.Document, page_no: int, contains: str, dx: float, dy: float) -> EditResult:
    """Move the paragraph/text block containing `contains` by (dx, dy) points, keeping its formatting."""
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    page = doc[page_no]
    found = _find(page, contains)
    if not found:
        return EditResult("not_found", warnings=[f"'{contains}' was not found on page {page_no + 1}."])
    return _move_block(page, found[0], dx, dy)


def block_at(page: pymupdf.Page, point: pymupdf.Point) -> dict | None:
    """The text block (as MuPDF groups it) under a point, or None."""
    for block in _blocks(page):
        visible = any(span["text"].strip() and span.get("alpha", 255) > 0
                      for line in block["lines"] for span in line["spans"])
        if visible and pymupdf.Rect(block["bbox"]).contains(point):  # not a scan's hidden OCR text
            return block
    return None


def move_block_at(doc: pymupdf.Document, page_no: int, point: pymupdf.Point, dx: float, dy: float) -> EditResult:
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    page = doc[page_no]
    block = block_at(page, point)
    if block is None:
        return EditResult("not_found", warnings=["That text is no longer there. Click it again."])
    return _move_block(page, block, dx, dy)


def _move_block(page: pymupdf.Page, block: dict, dx: float, dy: float) -> EditResult:
    cache = FontCache(page)
    old = pymupdf.Rect(block["bbox"])
    new = old + (dx, dy, dx, dy)
    if not page.rect.contains(new):
        return EditResult("overflow", "move", warnings=["The text would move off the page."])
    _remove_glyphs(page, [pymupdf.Rect(l["bbox"]) for l in block["lines"]])
    all_runs: list[Run] = []
    for line in block["lines"]:
        for span in line["spans"]:
            if not span["text"]:
                continue
            run = Run(span["text"], span)
            _write_runs(page, cache, [run], span["origin"][0] + dx, span["origin"][1] + dy)
            all_runs.append(run)
    warnings = []
    overlaps = [b for b in _blocks(page) if pymupdf.Rect(b["bbox"]).intersects(new) and
                not pymupdf.Rect(b["bbox"]).intersects(old)]
    if overlaps:
        warnings.append("The moved text overlaps other text.")
    return EditResult("ok", "move", _font_report(all_runs), warnings, old | new,
                      old_origin=(old.x0, old.y0), new_origin=(new.x0, new.y0))


# ---------------------------------------------------------------- new text

DEFAULT_SPAN = {"font": "Helvetica", "flags": 0, "size": 11.0, "color": 0, "text": "", "origin": (0, 0)}


def nearest_span(page: pymupdf.Page, point: pymupdf.Point) -> dict:
    """The text span closest to a point, to borrow its font, size and colour; a plain default when the
    page has no text."""
    best, best_d = None, float("inf")
    for line in _all_lines(page):
        for span in line["spans"]:
            if not span["text"].strip():
                continue
            r = pymupdf.Rect(span["bbox"])
            dx = max(r.x0 - point.x, 0, point.x - r.x1)
            dy = max(r.y0 - point.y, 0, point.y - r.y1)
            d = dx * dx + dy * dy * 4  # prefer text on the same line
            if d < best_d:
                best, best_d = span, d
    return best or dict(DEFAULT_SPAN)


def font_label(page: pymupdf.Page, span: dict) -> str:
    choice = FontCache(page).choose(span, "Sample text 0123456789")
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", choice.display_name).replace("-", " ")
    return " ".join(name.split())


def add_text(doc: pymupdf.Document, page_no: int, top_left: pymupdf.Point, text: str, size: float,
             bold: bool | None = None) -> EditResult:
    """Write new text with its top-left corner at a point (MuPDF coordinates), in the font and colour
    of the nearest text on the page. Lines are kept as typed (no wrapping)."""
    reason = check_can_edit(doc)
    if reason:
        return EditResult("permission_denied", warnings=[reason])
    lines = text.replace("\r\n", "\n").split("\n")
    if not any(l.strip() for l in lines):
        return EditResult("ok", "none")
    page = doc[page_no]
    like = nearest_span(page, top_left)
    span = {**like, "size": float(size), "origin": (0, 0)}
    if bold is not None and bold != bool(span["flags"] & 16):
        # Ask for the other weight of the same family; the font matcher finds it if it can.
        family = fonts.family_of(fonts.strip_subset(like["font"]))
        twin = next((sp for l in _all_lines(page) for sp in l["spans"]
                     if sp["text"].strip() and fonts.family_of(fonts.strip_subset(sp["font"])) == family
                     and fonts.style_of(sp["font"], sp["flags"])[0] == bold), None)
        if twin is not None:  # the same family in the other weight is already in this document
            span["font"], span["flags"] = twin["font"], twin["flags"]
        else:
            span["flags"] = (span["flags"] | 16) if bold else (span["flags"] & ~16)
            span["font"] = fonts.strip_subset(like["font"]).split("-")[0].split(",")[0] + ("-Bold" if bold else "")
    cache = FontCache(page)
    pitch = size * 1.2
    baseline = top_left.y + size * 0.8
    width = 0.0
    all_runs: list[Run] = []
    for i, line in enumerate(lines):
        if line:
            run = Run(line, span)
            end = _write_runs(page, cache, [run], top_left.x, baseline + i * pitch)
            width = max(width, end - top_left.x)
            all_runs.append(run)
    rect = pymupdf.Rect(top_left.x, top_left.y, top_left.x + width, top_left.y + pitch * len(lines))
    warnings = []
    if not page.rect.contains(rect):
        warnings.append("Part of the text is off the edge of the page.")
    return EditResult("ok", "add", _font_report(all_runs), warnings, rect)
