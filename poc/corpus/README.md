# Test corpus

Representative PDFs used to score the proofs of concept. All content is fictional.

- `public/`: freely redistributable samples, committed to the repository.
- `private/`: local-only samples (ignored by git). Use this for anything with real personal data.
- `manifest.csv`: every public file with its category, source and notes. Test passwords are listed here on purpose; they protect nothing real.
- `generate_gap_samples.py`: rebuilds the generated samples (word export, scan, protected, large).

## Coverage

| Category | Files | Gap still open |
|---|---|---|
| text | lorem-*.pdf | |
| financial-tables | financial-report.pdf | |
| multi-column | multi-column-newsletter.pdf | |
| form | fillable-form.pdf | |
| images-headers | word-export.pdf | Real-world exports from Microsoft Word on Windows |
| scanned | scanned.pdf | A genuine phone or scanner capture |
| protected | protected.pdf | |
| large | large-160-pages.pdf | A large file with many images |

The supplied samples all use non-embedded standard fonts. Most real documents embed subset fonts, which is the harder case for direct text editing, so `word-export.pdf` covers that.
