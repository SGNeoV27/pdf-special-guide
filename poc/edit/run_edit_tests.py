"""Run the direct-editing cases on the corpus and measure what each edit changed.

Usage (from the repository root):  python -m poc.edit.run_edit_tests

For each case it saves the edited PDF and a before/after PNG of the edited area to poc/output/edit/,
and records in results.csv / summary.md:
  status         what the editor did (ok, reflowed, overflow, no_text_layer, permission_denied...)
  text_ok        the new text is in the saved file and the old text is gone
  fonts          font actually used for the new text, and how it was chosen
  outside_change share of page pixels changed OUTSIDE the edited area (should be 0)
  shift_pt       how far the start of the edited text moved (should be 0 unless aligned right/centre)
"""

from __future__ import annotations

import csv
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

from .text_edit import EditResult, move_text_block, replace_text

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus" / "public"
OUT = ROOT / "output" / "edit"


@dataclass
class Case:
    name: str
    file: str
    kind: str          # replace | move
    old: str
    new: str = ""
    page: int = 0
    move: tuple[float, float] = (0, 0)
    password: str | None = None
    push: bool = True   # move following content when a paragraph changes height
    expect: str = "ok"  # status the case should end in


CASES = [
    Case("typo-same-length", "lorem-4-pages.pdf", "replace", "pharetra", "pharetre"),
    Case("word-longer-fits", "lorem-4-pages.pdf", "replace", "vestibulum at eros.", "vestibulum at eros, quickly."),
    Case("sentence-insert-reflow", "lorem-4-pages.pdf", "replace", "Aenean eu leo quam.",
         "Aenean eu leo quam, nec ultricies velit.", expect="reflowed"),
    Case("sentence-delete", "lorem-4-pages.pdf", "replace", " Maecenas faucibus mollis interdum.", "",
         expect="reflowed"),
    Case("heading-change", "financial-report.pdf", "replace", "Income statement", "Income statement (unaudited)"),
    Case("table-figure", "financial-report.pdf", "replace", "2,480", "2,515"),
    Case("kpi-bold-figure", "financial-report.pdf", "replace", "£386k", "£391k"),
    Case("column-heading", "multi-column-newsletter.pdf", "replace", "A closer look at the numbers",
         "A closer look at our numbers"),
    Case("column-paragraph-reflow", "multi-column-newsletter.pdf", "replace", "Customer response times improved,",
         "Customer response times improved markedly,", expect="reflowed"),
    Case("embedded-font-word-swap", "word-export.pdf", "replace", "fictional client", "imaginary client",
         expect="reflowed"),
    Case("embedded-font-typo", "word-export.pdf", "replace", "Review tolerance", "Review toleranse"),
    Case("embedded-bold-heading", "word-export.pdf", "replace", "1. Section heading 1", "1. Overview"),
    Case("justified-reflow", "word-export.pdf", "replace", "Income scenario scenario",
         "Income scenario and a new longer phrase for testing", expect="reflowed"),
    Case("paragraph-grow-push-down", "lorem-4-pages.pdf", "replace", "Proin id sem nec nulla consequat vulputate.",
         "Proin id sem nec nulla consequat vulputate. " * 6, expect="reflowed"),
    Case("paragraph-grow-no-push", "lorem-4-pages.pdf", "replace", "Proin id sem nec nulla consequat vulputate.",
         "Proin id sem nec nulla consequat vulputate. " * 6, push=False, expect="overflow"),
    Case("paragraph-page-full", "lorem-4-pages.pdf", "replace", "Proin id sem nec nulla consequat vulputate.",
         "Proin id sem nec nulla consequat vulputate. " * 60, expect="overflow"),
    Case("overflow-to-next-page", "lorem-2-pages.pdf", "replace", "Curabitur blandit tempus porttitor.",
         "Curabitur blandit tempus porttitor. " + "Integer posuere erat a ante venenatis dapibus. " * 18,
         expect="reflowed"),
    Case("overflow-to-new-page", "lorem-2-pages.pdf", "replace", "Curabitur blandit tempus porttitor.",
         "Curabitur blandit tempus porttitor. " + "Integer posuere erat a ante venenatis dapibus. " * 40,
         expect="reflowed"),
    # Neo's Word documents (Save As PDF and Print to PDF of the same file)
    Case("saveas-typo", "word-saveas-logo-table.pdf", "replace", "dolore magna aliqua", "dolore magna aliqa"),
    Case("saveas-grow-moves-image-table", "word-saveas-logo-table.pdf", "replace", "sed quia consequuntur",
         "sed quia consequuntur, and this added sentence makes the paragraph one line longer than before so",
         expect="reflowed"),
    Case("saveas-delete-moves-up", "word-saveas-logo-table.pdf", "replace",
         "Sed ut perspiciatis unde omnis iste natus error sit voluptatem accusantium ", "", expect="reflowed"),
    Case("saveas-table-cell", "word-saveas-logo-table.pdf", "replace", "Lark", "Larks"),
    Case("printpdf-typo", "word-printtopdf-logo-table.pdf", "replace", "dolore magna aliqua", "dolore magna aliqa"),
    Case("printpdf-grow-moves-image-table", "word-printtopdf-logo-table.pdf", "replace", "sed quia consequuntur",
         "sed quia consequuntur, and this added sentence makes the paragraph one line longer than before so",
         expect="reflowed"),
    Case("printpdf-table-cell", "word-printtopdf-logo-table.pdf", "replace", "Lark", "Larks"),
    Case("move-block", "multi-column-newsletter.pdf", "move", "A closer look at the numbers", move=(0, 6)),
    Case("scanned-page", "scanned.pdf", "replace", "Revenue", "Turnover", expect="no_text_layer"),
    Case("protected-user-pw", "protected.pdf", "replace", "pharetra", "pharetre", password="open-sesame",
         expect="permission_denied"),
    Case("protected-owner-pw", "protected.pdf", "replace", "pharetra", "pharetre", password="owner-secret"),
]


def _render(page: pymupdf.Page) -> np.ndarray:
    pix = page.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()


def outside_change(before: np.ndarray, after: np.ndarray, region: pymupdf.Rect | None, page_rect) -> float:
    diff = np.abs(before.astype(int) - after.astype(int)) > 40
    if region is not None:
        scale = before.shape[1] / page_rect.width
        r = (region + (-3, -3, 3, 3)) * scale
        diff[max(0, int(r.y0)):int(r.y1) + 1, max(0, int(r.x0)):int(r.x1) + 1] = False
    return round(float(diff.mean()), 5)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def run_case(case: Case) -> dict:
    doc = pymupdf.open(CORPUS / case.file)
    if case.password:
        doc.authenticate(case.password)
    page = doc[case.page]
    before = _render(page) if not doc.is_encrypted else None
    before_text = _norm(" ".join(p.get_text() for p in doc)) if not doc.is_encrypted else ""
    doc_pages = doc.page_count
    started = time.perf_counter()
    if case.kind == "move":
        result: EditResult = move_text_block(doc, case.page, case.old, *case.move)
    else:
        result = replace_text(doc, case.page, case.old, case.new, push_content=case.push)
    row = {"case": case.name, "file": case.file, "expected": case.expect, "status": result.status,
           "method": result.method, "fonts": "; ".join(result.fonts_used),
           "warnings": " ".join(result.warnings), "ms": round((time.perf_counter() - started) * 1000)}
    if result.applied:
        out = OUT / f"{case.name}.pdf"
        doc.save(out, garbage=3, deflate=True)
        with pymupdf.open(out) as saved:
            if saved.is_encrypted:
                saved.authenticate(case.password or "")
            spage = saved[case.page]
            after = _render(spage)
            text = _norm(" ".join(p.get_text() for p in saved))
            row["pages"] = f"{doc_pages}->{saved.page_count}"
            if case.kind == "replace":
                # The old text may occur more than once on the page: exactly one occurrence must go.
                new_ok = text.count(_norm(case.new)) == before_text.count(_norm(case.new)) + 1 \
                    if case.new.strip() else True
                old_ok = case.old in case.new or text.count(_norm(case.old)) == before_text.count(_norm(case.old)) - 1
                row["text_ok"] = new_ok and old_ok
            else:
                row["text_ok"] = _norm(case.old) in text
            row["outside_change"] = outside_change(before, after, result.region, spage.rect)
            if result.old_origin and result.new_origin:
                row["shift_pt"] = round(abs(result.new_origin[0] - result.old_origin[0] - case.move[0]) +
                                        abs(result.new_origin[1] - result.old_origin[1] - case.move[1]), 2)
            _snapshot(CORPUS / case.file, out, case, result.region)
    row["pass"] = row["status"] == case.expect and row.get("text_ok", True) is not False and \
        row.get("outside_change", 0) < 0.001
    doc.close()
    return row


def _snapshot(src: Path, edited: Path, case: Case, region: pymupdf.Rect | None) -> None:
    """Before/after crop of the edited area, stacked vertically."""
    with pymupdf.open(src) as a, pymupdf.open(edited) as b:
        for d in (a, b):
            if d.is_encrypted:
                d.authenticate(case.password or "")
        r = (region or a[case.page].rect) + (-30, -14, 30, 14)
        r &= a[case.page].rect
        pa = a[case.page].get_pixmap(dpi=110, clip=r)
        pb = b[case.page].get_pixmap(dpi=110, clip=r)
        canvas = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, pa.width, pa.height * 2 + 6), False)
        canvas.clear_with(180)
        canvas.copy(pa, pa.irect)
        pb.set_origin(0, pa.height + 6)
        canvas.copy(pb, pb.irect)
        canvas.save(OUT / f"{case.name}.png")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for case in CASES:
        try:
            row = run_case(case)
        except Exception as exc:  # a crash is a result too
            row = {"case": case.name, "file": case.file, "expected": case.expect, "status": f"error: {exc}",
                   "pass": False}
        print(row)
        rows.append(row)
    fields = ["case", "file", "expected", "status", "pass", "method", "text_ok", "outside_change", "shift_pt", "pages",
              "fonts", "ms", "warnings"]
    with (OUT / "results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    lines = ["# Direct text editing results", "", f"Passed {sum(bool(r['pass']) for r in rows)} of {len(rows)} cases.",
             "", "| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(str(r.get(k, "")) for k in fields) + " |" for r in rows]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
