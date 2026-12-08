# PDF to Word proof of concept: first results

- **Date:** 2026-12-08
- **Corpus:** 12 files in `poc/corpus/public` (see its manifest)
- **Raw results:** [convert-results-2026-12-08.csv](convert-results-2026-12-08.csv)
- **Re-run:** `python -m poc.convert.run_benchmark` (outputs to `poc/output/convert/`)
- **Renderer for scoring:** LibreOffice (Linux run). On a Windows PC with Word installed, the benchmark renders with Word instead and also runs Word's own conversion as a reference.

## Candidates

| Candidate | What it does | Licence |
|---|---|---|
| pdf2docx | Rebuilds Word paragraphs, tables, images and links from PDF layout | AGPL-3.0 |
| libreoffice | LibreOffice's PDF import, saved as .docx | MPL-2.0 (separate program) |
| ocr+pdf2docx | OCRmyPDF/Tesseract text layer, then pdf2docx | MPL-2.0 / Apache-2.0 / AGPL-3.0 |
| ocr-rebuild+pdf2docx | As above, but OCR text is redrawn as real text before pdf2docx | same |

## Averages over the 12 files

| Candidate | Text match | Visual match | Text editable in normal paragraphs |
|---|---|---|---|
| pdf2docx | 0.90 | 0.89 | 92% (all but the scan) |
| libreoffice | 0.60 | 0.66 | 0% |
| ocr+pdf2docx | 0.90 | 0.89 | 92% |
| **ocr-rebuild+pdf2docx** | **0.97** | **0.89** | **100%** |

## What we learned

1. **pdf2docx is the clear base for digital PDFs.** Text match 0.96 to 0.999, tables come through as real Word tables (the financial report's income statement included), hyperlinks survive, and 160 pages convert in about 10 seconds.
2. **LibreOffice is not suitable.** Every line becomes a separate floating text box, so the result looks roughly right but is not genuinely editable, and table content disappears. Ruled out as a PDF to Word converter (still useful for Word to PDF).
3. **Scans need our own step.** Both pdf2docx and the plain OCR route turn a scan into a Word file that only contains pictures, because pdf2docx ignores OCR's invisible text. Redrawing the OCR text as visible text first (ocr-rebuild) fixes editability (text match 0.85 on a deliberately poor scan), but layout is rough: uneven word spacing, no bold, and table lines and shading are lost.
4. **Known gaps in pdf2docx output to fix or work around:**
   - Running headers and footers stay in the page body (usually as a one-row table) instead of becoming real Word headers/footers. Page numbers are therefore static text.
   - Fillable forms: the fields are lost and the layout overflows (2 pages became 10). Forms should be handled separately (fill and flatten, or map to Word content controls), not through plain conversion.
5. **The visual score is strict.** The word-export file scores 0.55 even though it looks almost identical side by side, because a small vertical shift lowers the score a lot. Use it to compare candidates on the same file, not as an absolute measure.

## Recommendation so far

Use **pdf2docx as the conversion engine**, wrapped in our own pre- and post-processing:
- before: OCR plus visible-text rebuild for scanned pages
- after: move repeated top/bottom content into real Word headers/footers with live page numbers

This keeps the stack free and AGPL-compatible. The next round should improve the scan layout (line-level text, font size and weight estimates, keeping logos) and run the benchmark on Windows against Word's own conversion.

## Still to test

- Run on Windows with Microsoft Word as renderer and reference
- Real-world Word exports and genuine scanner/phone captures
- Documents with many images, multi-column flowing text across pages, right-to-left or non-Latin scripts
