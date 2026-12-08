# Phase 1 proofs of concept

Two experiments decide the rest of the architecture:

1. **PDF to Word** (`poc/convert/`): compares converters on the test corpus and scores how closely each Word file matches its source. First results: [docs/poc/pdf-to-word-findings.md](../docs/poc/pdf-to-word-findings.md).
2. **Direct text editing** (`poc/edit/`): change, insert and delete existing text, re-wrap paragraphs and move the content below. First results: [docs/poc/text-editing-findings.md](../docs/poc/text-editing-findings.md). Run with `python -m poc.edit.run_edit_tests`.

## Setup on Windows

1. Python 3.12+ from python.org (tick "Add python.exe to PATH").
2. Optional but recommended for the full comparison:
   - [LibreOffice](https://www.libreoffice.org/download/) (used to render Word files when Microsoft Word is not installed, and as a candidate)
   - [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) and [Ghostscript](https://ghostscript.com/releases/gsdnld.html) (for the OCR routes). Add both to PATH.
   - Microsoft Word, if installed, is used automatically to render results and as a reference converter.
3. In PowerShell, from the repository folder:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r poc\requirements.txt
   pytest
   python -m poc.convert.run_benchmark            # add --with-word to compare with Word (see converters.py)
   ```

Results appear in `poc\output\convert\`: a `.docx` and a side-by-side `.png` for every file and converter, plus `summary.md` and `results.csv`. Tests that need a missing tool are skipped, not failed.
