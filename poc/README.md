# Phase 1 proofs of concept

Two experiments decide the rest of the architecture:

1. **PDF to Word** (`poc/convert/`): compare pdf2docx, LibreOffice and an OCR route on the test corpus and score how closely each Word file matches its source.
2. **Direct text editing** (`poc/edit/`): change, insert and delete existing text with PyMuPDF and measure whether fonts, spacing and surrounding layout survive.

Both are added in later commits. `poc/tests/test_environment.py` checks the toolchain works on your machine.
