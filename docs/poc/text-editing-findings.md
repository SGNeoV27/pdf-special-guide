# Direct editing of existing text: first results

- **Date:** 2026-12-08
- **Code:** `poc/edit/text_edit.py` (editor), `poc/fonts.py` (font matching, shared with PDF to Word)
- **Run:** `python -m poc.edit.run_edit_tests` (outputs to `poc/output/edit/`), or `pytest`
- **Raw results:** [edit-results-2026-12-08.csv](edit-results-2026-12-08.csv)

## Result

**29 of 29 cases behave as intended**, across the supplied samples, Neo's Word exports (Save As PDF and Print to PDF), an embedded-font document, a scan and a protected file. In every applied edit, nothing outside the edited area changed (pixel comparison at 100 dpi) and the saved text is correct.

## How it works

PDFs store positioned glyphs, not paragraphs. The editor:

1. Rebuilds paragraphs from line positions, sizes and weights (PDF writers group text differently, so their own "blocks" can't be trusted).
2. Removes only the glyphs being changed. Images and drawings are untouched.
3. Writes the new text at the same baseline, size and colour, keeping the alignment (left, right, centred or justified).
4. If the text no longer fits, it re-wraps the paragraph from the edited line onward. Lines above the edit keep their original glyphs.
5. **If the paragraph gains or loses lines, everything below it moves down or up** (option c). That includes images, tables and text. The moved content is copied exactly from the original page and stays editable.
6. **Content pushed past the footer continues on the next page.** Whole lines, images and table rows move, and are never cut in half. If the next page has room, its content moves down to make space. Otherwise a new page is inserted after the current one, carrying the same header and footer.

## Fonts

| Situation | What happens | Exact? |
|---|---|---|
| Standard PDF fonts (Helvetica, Times, Courier) | Built-in copy used | Yes |
| Embedded font contains every needed character | Original embedded font reused | Yes |
| Same font installed on the PC | Installed font used | Yes |
| Metric twin installed (Calibri↔Carlito, Arial↔Liberation Sans, Times New Roman↔Liberation Serif, Cambria↔Caladea) | Twin used, same letter widths | Near |
| None of the above | Helvetica of matching weight, flagged in the result | No |

PDFs usually embed only the letters they use. So typing a letter that isn't in the document needs the font installed. Microsoft Print to PDF hides font names ("CIDFont+F1"), but the real name (Aptos) is recovered from the embedded font itself.

**Caveat for Neo's documents:** this test machine doesn't have Aptos, so where new letters were needed the new text fell back to Helvetica. On a Windows PC with Microsoft 365, Aptos is installed (including Microsoft's cloud-font folder, which the code also searches), so it would be used instead. This must be confirmed in the Windows run.

## What it refuses, and why (never faked)

| Case | Response |
|---|---|
| Scanned page (no text layer) | Explains there's no text; offers OCR or adding text on top |
| Protected file opened with the user password only, editing not permitted | Refuses; needs the owner password. Never bypasses protection |
| The edited paragraph itself would grow past the footer | Refuses; splitting the edited paragraph across pages isn't built yet |
| Content to move is taller than a page | Refuses |
| Option to keep the rest of the page fixed (`push_content=False`) | Refuses edits that would overlap content below |

## Known limits and next steps

1. **Flowing onto the next page** works for one step: to the next page if it has room, else a new page. Still to do: cascading through several full pages, renumbering copied page-number footers (currently flagged), and splitting the edited paragraph itself across a page break.
2. **Edits across several paragraphs**, and selections that span lines, aren't supported yet.
3. **Mixed styles within a re-wrapped paragraph** are kept word by word, but new text takes the style of the run it was typed into.
4. **Moving content up** leaves any background shading behind the paragraph unchanged. Images behind a paragraph that extend below it block the move.
5. **Windows run:** confirm Aptos/Calibri are picked up as installed fonts, and test real documents with headers, footers and multiple columns.
6. A **Windows-installed-font check in CI** (windows-latest has Calibri, Cambria, Arial) would catch font-matching regressions.

## Windows run on Neo's PC (2026-12-08)

60 tests passed, 1 skipped (Tesseract not installed). **29 of 29 editing cases passed.** Aptos was found in Microsoft 365's cloud-font folder in all four styles, so edits on both of Neo's Word PDFs (Save As and Print to PDF) kept Aptos: small fixes reused the embedded font, and larger rewrites used the installed Aptos. Helvetica maps to Arial and Carlito to Calibri for Word output. Regular Cambria (in a .ttc file) was missed by the font index; .ttc files are now read.
