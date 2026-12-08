"""Requests the engine understands. Each takes a params dict, returns JSON data."""

from __future__ import annotations

import os
import platform
import sys

import pymupdf

from footes_engine import __version__, recent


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


def _load(path, password) -> tuple[pymupdf.Document, dict]:
    """Open a PDF from a copy in memory, so the user's file is never locked.

    Returns the document and the facts the interface shows. A protected file
    with no password comes back still locked, with needs_password=True.
    """
    if not path or not isinstance(path, str):
        raise EngineError("bad_request", "No file path was given.")
    if not os.path.isfile(path):
        raise EngineError("not_found", f"The file could not be found: {path}")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise EngineError("cannot_read", f"The file could not be read ({exc.strerror}).")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several types for bad files
        raise EngineError("not_a_pdf", f"This file could not be opened as a PDF ({exc}).")
    try:
        if not doc.is_pdf or (doc.page_count == 0 and not doc.needs_pass):
            raise EngineError("not_a_pdf", "This file is not a readable PDF.")
        needs_password = bool(doc.needs_pass)
        unlocked = not needs_password
        if needs_password and password:
            unlocked = bool(doc.authenticate(password))
            if not unlocked:
                raise EngineError("wrong_password", "The password is not correct.")
        info = {
            "path": os.path.abspath(path),
            "name": os.path.basename(path),
            "size_bytes": len(data),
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
                repaired=bool(doc.is_repaired),
            )
        return doc, info
    except BaseException:
        doc.close()
        raise


def document_info(params: dict) -> dict:
    """Basic facts about a PDF, without keeping it open."""
    doc, info = _load(params.get("path"), params.get("password"))
    doc.close()
    return info


# Documents the user has open, by id. The engine owns them; the interface
# refers to them by id only.
_open_docs: dict[str, pymupdf.Document] = {}
_next_doc = 0


def document_open(params: dict) -> dict:
    """Open a PDF for viewing and editing. A locked file is not kept open."""
    global _next_doc
    doc, info = _load(params.get("path"), params.get("password"))
    if info["needs_password"]:
        doc.close()
        return info
    _next_doc += 1
    doc_id = f"doc{_next_doc}"
    _open_docs[doc_id] = doc
    info["doc_id"] = doc_id
    recent.add(info["path"], info["name"], info.get("page_count"))
    return info


def document_close(params: dict) -> dict:
    doc = _open_docs.pop(params.get("doc_id"), None)
    if doc is not None:
        doc.close()
    return {"closed": doc is not None}


def get_document(doc_id) -> pymupdf.Document:
    doc = _open_docs.get(doc_id)
    if doc is None:
        raise EngineError("not_open", "That document is no longer open.")
    return doc


def recent_list(params: dict) -> dict:
    return {"files": recent.list_files(int(params.get("limit", 15)))}


def recent_remove(params: dict) -> dict:
    recent.remove(params.get("path", ""))
    return {"removed": True}


def recent_clear(params: dict) -> dict:
    recent.clear()
    return {"cleared": True}


METHODS = {
    "ping": ping,
    "version": version,
    "document.info": document_info,
    "document.open": document_open,
    "document.close": document_close,
    "recent.list": recent_list,
    "recent.remove": recent_remove,
    "recent.clear": recent_clear,
}
