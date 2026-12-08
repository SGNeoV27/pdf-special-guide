"""PDF to Word conversion, run in its own process so a slow or crashing file
can never freeze the app.

The engine starts:  <engine> --worker convert <input.pdf> <output.docx> <method>
and writes the document's password (or an empty line) to the worker's stdin.
The worker prints JSON lines: {"progress": 0.4, "message": "..."} and finally
{"done": true, ...} or {"error": "..."}.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


# Where progress goes. The worker points this at the real stdout and sends
# everything else (pdf2docx prints a lot) to stderr.
_out = sys.stdout


def _say(**msg) -> None:
    _out.write(json.dumps(msg) + "\n")
    _out.flush()


class _ProgressFromLog(logging.Handler):
    """pdf2docx reports each page in its log ("(3/12) Page 3"); turn that into progress."""

    PAGE = re.compile(r"\((\d+)/(\d+)\)\s*Page")

    def __init__(self, phase_start: float, phase_size: float):
        super().__init__()
        self.start, self.size = phase_start, phase_size
        self.passes = 0

    def emit(self, record):
        text = record.getMessage()
        if text.startswith("[") and "Parsing pages" in text:
            self.passes = 1
        elif "Creating pages" in text:
            self.passes = 2
        m = self.PAGE.search(text)
        if m and self.passes:
            done, total = int(m.group(1)), int(m.group(2))
            frac = ((self.passes - 1) + done / total) / 2
            stage = "Reading page" if self.passes == 1 else "Writing page"
            _say(progress=round(self.start + self.size * frac, 3), message=f"{stage} {done} of {total}")


def convert_pdf2docx(pdf: Path, out: Path, password: str | None) -> dict:
    from pdf2docx import Converter

    from footes_engine.fontmatch import match_fonts

    handler = _ProgressFromLog(0.02, 0.9)
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    cv = Converter(str(pdf), password=password) if password else Converter(str(pdf))
    try:
        cv.convert(str(out))
    finally:
        cv.close()
    _say(progress=0.95, message="Matching fonts")
    changed = match_fonts(out)
    return {"fonts_changed": changed}


def word_available() -> bool:
    """True when Microsoft Word is installed (Windows only)."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"))
        return True
    except OSError:
        return False


def _word_prompt_disabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Office\16.0\Word\Options") as key:
            return winreg.QueryValueEx(key, "DisableConvertPdfWarning")[0] == 1
    except OSError:
        return False


def convert_word(pdf: Path, out: Path, password: str | None) -> dict:
    """Microsoft Word's own conversion, using the user's copy of Word."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    _say(progress=0.05, message="Starting Microsoft Word")
    word = win32com.client.DispatchEx("Word.Application")
    # Word shows a one-off notice before converting a PDF. If the user hasn't
    # turned it off, keep Word visible so they can answer it; a hidden Word would wait forever.
    word.Visible = not _word_prompt_disabled()
    word.DisplayAlerts = 0
    try:
        # Word can't open PDFs inside OneDrive folders: work on local copies.
        with tempfile.TemporaryDirectory() as tmp:
            local_pdf = Path(tmp, "input.pdf")
            local_docx = Path(tmp, "output.docx")
            shutil.copy(pdf, local_pdf)
            _say(progress=0.2, message="Microsoft Word is converting the file")
            kwargs = {"ConfirmConversions": False, "ReadOnly": True}
            if password:
                kwargs["PasswordDocument"] = password
            doc = word.Documents.Open(str(local_pdf), **kwargs)
            doc.SaveAs2(str(local_docx), FileFormat=16)  # .docx
            doc.Close(False)
            shutil.copy(local_docx, out)
    finally:
        word.Quit()
    return {}


METHODS = {"pdf2docx": convert_pdf2docx, "word": convert_word}


def run_worker(args: list[str]) -> int:
    src, dest, method = Path(args[0]), Path(args[1]), args[2]
    password = sys.stdin.readline().rstrip("\n") or None
    global _out
    _out = sys.stdout
    sys.stdout = sys.stderr
    tmp = dest.with_name(f".~{dest.stem}.{os.getpid()}.docx.tmp")
    try:
        _say(progress=0.01, message="Starting")
        extra = METHODS[method](src, tmp, password)
        if not tmp.exists() or tmp.stat().st_size == 0:
            raise RuntimeError("No Word file was produced.")
        os.replace(tmp, dest)
        _say(done=True, path=str(dest), **extra)
        return 0
    except Exception as exc:  # report every failure to the engine as text
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        _say(error=f"{type(exc).__name__}: {exc}")
        return 1
