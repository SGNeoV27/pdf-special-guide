# Footes PDF Editor

An open-source Windows desktop application for viewing, editing, converting, organising and protecting PDF documents. Documents are processed locally on your computer.

**Status:** Phase 1 (research and proofs of concept). Nothing here is ready for everyday use yet.

Licensed under the [GNU Affero General Public License v3.0](LICENSE). See [docs/decisions/0001-licence.md](docs/decisions/0001-licence.md) for why.

## Repository layout

| Folder | Purpose |
|---|---|
| `poc/` | Phase 1 proofs of concept: PDF to Word conversion and direct editing of existing text |
| `poc/corpus/` | Test PDFs. `public/` is committed; `private/` stays on your PC and is never pushed |
| `docs/decisions/` | Architecture decision records (one file per key decision) |
| `.github/workflows/` | Automated Windows builds and tests |

## Running the proofs of concept on Windows

1. Install [Python 3.12 or later](https://www.python.org/downloads/windows/) (tick "Add python.exe to PATH").
2. Open PowerShell in this folder and run:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r poc\requirements.txt
   pytest poc\tests
   ```

More detailed instructions for each proof of concept are in [poc/README.md](poc/README.md).

## The app (in progress)

```
app/      Desktop app: Tauri 2 shell (Rust) + React/TypeScript interface
engine/   Document engine: Python + PyMuPDF, runs beside the app, one JSON request per line
```

Build it yourself (needs Python 3.12, Node 22 and Rust):

```
pip install -r engine/requirements-dev.txt
python engine/build_sidecar.py        # packs the engine into app/src-tauri/engine-dist/
cd app && npm ci && npx tauri build   # installer in app/src-tauri/target/release/bundle/nsis/
```

Every push builds the Windows installer on GitHub and runs `footes-pdf-editor --self-test`,
which starts the bundled engine and checks it answers. The installer is attached to the run.
