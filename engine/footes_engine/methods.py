"""Requests the engine understands. Each takes a params dict, returns JSON data."""

from __future__ import annotations

import os
import platform
import sys

import pymupdf

from footes_engine import __version__


class EngineError(Exception):
    """An error the interface can show to the user as it is."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def ping(params: dict) -> dict:
    return {"pong": True}


def version(params: dict) -> dict:
    return {
        "engine": __version__,
        "python": platform.python_version(),
        "pymupdf": pymupdf.VersionBind,
        "mupdf": pymupdf.VersionFitz,
        "platform": sys.platform,
    }


def document_info(params: dict) -> dict:
    """Basic facts about a PDF, without changing it."""
    path = params.get("path")
    if not path or not isinstance(path, str):
        raise EngineError("bad_request", "No file path was given.")
    if not os.path.isfile(path):
        raise EngineError("not_found", f"The file could not be found: {path}")
    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # PyMuPDF raises several types for bad files
        raise EngineError("not_a_pdf", f"This file could not be opened as a PDF ({exc}).")
    try:
        if not doc.is_pdf:
            raise EngineError("not_a_pdf", "This file is not a PDF.")
        needs_password = bool(doc.needs_pass)
        unlocked = not needs_password
        password = params.get("password")
        if needs_password and password:
            unlocked = bool(doc.authenticate(password))
            if not unlocked:
                raise EngineError("wrong_password", "The password is not correct.")
        info = {
            "path": os.path.abspath(path),
            "name": os.path.basename(path),
            "size_bytes": os.path.getsize(path),
            "encrypted": bool(doc.is_encrypted) or needs_password,
            "needs_password": needs_password and not unlocked,
        }
        if unlocked:
            meta = doc.metadata or {}
            info.update(
                page_count=doc.page_count,
                title=meta.get("title") or "",
                author=meta.get("author") or "",
                producer=meta.get("producer") or "",
                can_modify=bool(doc.permissions & pymupdf.PDF_PERM_MODIFY),
            )
        return info
    finally:
        doc.close()


METHODS = {
    "ping": ping,
    "version": version,
    "document.info": document_info,
}
