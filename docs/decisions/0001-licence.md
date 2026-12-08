# 0001: Licence the application under AGPL-3.0

- **Status:** Accepted (provisional, to be reviewed after the Phase 1 proofs of concept)
- **Date:** 2026-12-08

## Context

The brief requires free and open-source components only. The strongest free candidates for the two critical features, direct editing of existing PDF text and PDF to Word conversion, are PyMuPDF (MuPDF) and pdf2docx, which builds on it. PyMuPDF is licensed under AGPL-3.0 (pdf2docx itself is MIT but requires PyMuPDF). Distributing an application that includes PyMuPDF requires the whole application to be released under AGPL-3.0. The alternative, MuPDF's commercial licence, is paid and therefore ruled out.

## Decision

Release the application source under AGPL-3.0. All other dependencies must be AGPL-compatible (for example MIT, BSD, Apache-2.0, MPL-2.0, LGPL, GPL-3.0).

## Consequences

- Source code stays public. Anyone receiving the app may obtain and reuse the source under the same terms.
- The app may still be distributed and sold.
- A permissive licence (such as MIT) would require replacing PyMuPDF with permissively licensed tools (PDFium, pypdf, qpdf, pdf.js, LibreOffice as a separate process).
- While the owner is the sole copyright holder, the licence can still be changed. The Phase 1 results will show whether a permissive stack is good enough to justify that.
