"""Run every converter over the test corpus and write a scored comparison.

Usage (from the repository root):
    python -m poc.convert.run_benchmark [--only FILE ...] [--converters NAME ...]

Outputs go to poc/output/convert/: one .docx per file and converter, a side-by-side PNG of page 1,
results.csv and summary.md.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import pymupdf

from .converters import CONVERTERS

TIMEOUT_SECONDS = 900
from .score import pdf_text, score

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
OUT = ROOT / "output" / "convert"
# Text the Word output should contain, when it differs from the PDF's own text layer.
REFERENCE = {"scanned.pdf": "financial-report.pdf"}
PASSWORDS = {"protected.pdf": "open-sesame"}  # test data only, see corpus/manifest.csv


def prepare(src: Path, tmp: Path) -> Path:
    """Return a PDF the converters can read: protected files are opened with their (known) password."""
    if src.name not in PASSWORDS:
        return src
    out = tmp / src.name
    with pymupdf.open(src) as doc:
        if not doc.authenticate(PASSWORDS[src.name]):
            raise RuntimeError("wrong password")
        doc.save(out)  # saved without encryption, inside a temp folder only
    return out


def _end_started_word(docx_out: Path) -> None:
    """End only the hidden Word process a timed-out conversion started (recorded by the converter)."""
    pid_file = docx_out.with_suffix(".wordpid")
    if not pid_file.exists():
        return
    for pid in pid_file.read_text().split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
    pid_file.unlink(missing_ok=True)


def side_by_side(source: Path, rendered: Path, out_png: Path) -> None:
    with pymupdf.open(source) as a, pymupdf.open(rendered) as b:
        pa = a[0].get_pixmap(dpi=50)
        pb = b[0].get_pixmap(dpi=50) if b.page_count else None
        width = pa.width + (pb.width if pb else 0) + 10
        height = max(pa.height, pb.height if pb else 0)
        canvas = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
        canvas.clear_with(200)
        canvas.copy(pa, pa.irect)
        if pb:
            pb.set_origin(pa.width + 10, 0)
            canvas.copy(pb, pb.irect)
        canvas.save(out_png)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", help="corpus file names to include")
    parser.add_argument("--converters", nargs="*", choices=list(CONVERTERS),
                        default=[c for c in CONVERTERS if c != "word-reference"])
    parser.add_argument("--with-word", action="store_true",
                        help="also run Microsoft Word's own PDF conversion as a reference (see converters.py)")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_SECONDS, help="seconds per conversion")
    args = parser.parse_args()
    if args.with_word and "word-reference" not in args.converters:
        args.converters.append("word-reference")

    timeout = args.timeout
    rows = list(csv.DictReader((CORPUS / "manifest.csv").open(encoding="utf-8")))
    if args.only:
        rows = [r for r in rows if r["file"] in args.only]
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    for row in rows:
        src = CORPUS / "public" / row["file"]
        ref_src = CORPUS / "public" / REFERENCE.get(row["file"], row["file"])
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            readable = prepare(src, tmp)
            reference_text = pdf_text(prepare(ref_src, tmp))
            for name in args.converters:
                stem = f"{src.stem}__{name.replace('+', '-')}"
                docx_out = OUT / f"{stem}.docx"
                result = {"file": row["file"], "category": row["category"], "converter": name}
                started = time.perf_counter()
                try:
                    # Each conversion runs in its own process so a hang or crash can be timed out
                    # without stopping the run (the app will need the same isolation).
                    proc = subprocess.run(
                        [sys.executable, "-m", "poc.convert.converters", name, str(readable), str(docx_out)],
                        cwd=ROOT.parent, capture_output=True, text=True, timeout=timeout,
                    )
                    if proc.returncode != 0:
                        raise RuntimeError((proc.stderr.strip().splitlines() or ["failed"])[-1])
                    result["seconds"] = round(time.perf_counter() - started, 1)
                    scored = score(readable, docx_out, reference_text, tmp)
                    rendered = scored.pop("rendered_pdf")
                    side_by_side(readable, rendered, OUT / f"{stem}.png")
                    result.update(scored)
                    result["status"] = "ok"
                except subprocess.TimeoutExpired:
                    result["seconds"] = round(time.perf_counter() - started, 1)
                    result["status"] = f"error: timed out after {timeout} s"
                    _end_started_word(docx_out)
                except Exception as exc:  # record and continue; one failure must not stop the run
                    result["seconds"] = round(time.perf_counter() - started, 1)
                    result["status"] = f"error: {exc}".splitlines()[0][:200]
                    (OUT / f"{stem}.error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                print(result, flush=True)  # progress as each conversion finishes
                results.append(result)

    fields = ["file", "category", "converter", "status", "seconds", "text_similarity", "visual_similarity",
              "editable_share", "page_delta", "tables", "images", "hyperlinks", "has_header_footer", "renderer"]
    with (OUT / "results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    write_summary(results, fields)
    return 0


def write_summary(results: list[dict], fields: list[str]) -> None:
    lines = ["# PDF to Word benchmark results", "", "| " + " | ".join(fields) + " |",
             "|" + "---|" * len(fields)]
    for r in results:
        lines.append("| " + " | ".join(str(r.get(f, "")) for f in fields) + " |")
    lines += ["", "## Averages per converter (successful runs)", "",
              "| converter | runs ok | text | visual | editable |", "|---|---|---|---|---|"]
    for name in dict.fromkeys(r["converter"] for r in results):
        ok = [r for r in results if r["converter"] == name and r["status"] == "ok"]
        avg = lambda k: round(sum(r[k] for r in ok) / len(ok), 3) if ok else "-"  # noqa: E731
        lines.append(f"| {name} | {len(ok)}/{sum(r['converter'] == name for r in results)} | "
                     f"{avg('text_similarity')} | {avg('visual_similarity')} | {avg('editable_share')} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
