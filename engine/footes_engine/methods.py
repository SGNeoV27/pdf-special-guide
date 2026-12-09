"""Requests the engine understands. Each takes a params dict, returns JSON data."""

from __future__ import annotations

import os
import platform
import secrets
import shutil
import sys
import tempfile

import pymupdf

from footes_engine import __version__, editing, fonts, images, jobs, recent, settings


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
                scanned=_is_scanned(doc),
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
# Passwords of protected documents, kept in memory only so that copies written
# for the viewer stay protected. Never written to disk or logged.
_passwords: dict[str, str] = {}
# Where each document came from, and how that file looked when opened, so a
# save can tell if another program changed it in the meantime.
_sources: dict[str, dict] = {}
# Edit history: document bytes before each change, for undo and redo.
_undo: dict[str, list[bytes]] = {}
_redo: dict[str, list[bytes]] = {}
# Changes since the document was opened (0 = untouched) and since it was last saved.
_version: dict[str, int] = {}
_saved_version: dict[str, int] = {}
UNDO_LIMIT = 30
_next_doc = 0


def _register_new(doc: pymupdf.Document, name: str, path: str) -> dict:
    """Keep a document made here (not read from a PDF file) open, as unsaved work."""
    global _next_doc
    _next_doc += 1
    doc_id = f"doc{_next_doc}"
    _open_docs[doc_id] = doc
    _sources[doc_id] = {}  # no PDF file behind it yet: Save always asks for a name
    _version[doc_id] = 1
    _saved_version[doc_id] = 0
    return {
        "doc_id": doc_id, "path": path, "name": name, "size_bytes": 0, "encrypted": False,
        "needs_password": False, "page_count": doc.page_count, "title": "", "author": "", "producer": "",
        "can_modify": True, "repaired": False, "scanned": True, "from_pictures": True,
    }


def _pictures(paths) -> pymupdf.Document:
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise EngineError("bad_request", "No pictures were given.")
    for p in paths:
        if not os.path.isfile(p):
            raise EngineError("not_found", f"The file could not be found: {p}")
    try:
        return images.pictures_to_pdf(paths)
    except ValueError as exc:
        raise EngineError("bad_image", str(exc))


def document_from_pictures(params: dict) -> dict:
    """Make one PDF from several pictures, in the order given. It stays unsaved until Save As."""
    paths = params.get("paths")
    doc = _pictures(paths)
    name = params.get("name") if isinstance(params.get("name"), str) else "Pictures.pdf"
    return _register_new(doc, name, os.path.join(os.path.dirname(os.path.abspath(paths[0])), name))


def document_open(params: dict) -> dict:
    """Open a PDF for viewing and editing. A locked file is not kept open. A picture file opens as
    a new, unsaved PDF of one page."""
    global _next_doc
    path = params.get("path")
    if images.is_picture(path) or (isinstance(path, str) and path.lower().endswith((".heic", ".heif"))):
        doc = _pictures([path])
        stem = os.path.splitext(os.path.basename(path))[0]
        return _register_new(doc, stem + ".pdf", os.path.abspath(path))
    doc, info = _load(params.get("path"), params.get("password"))
    if info["needs_password"]:
        doc.close()
        return info
    _next_doc += 1
    doc_id = f"doc{_next_doc}"
    _open_docs[doc_id] = doc
    if info["encrypted"] and params.get("password"):
        _passwords[doc_id] = params["password"]
    _sources[doc_id] = {"path": info["path"], "stamp": _stamp(info["path"])}
    info["doc_id"] = doc_id
    recent.add(info["path"], info["name"], info.get("page_count"))
    return info


def document_close(params: dict) -> dict:
    _passwords.pop(params.get("doc_id"), None)
    for store in (_sources, _undo, _redo, _version, _saved_version):
        store.pop(params.get("doc_id"), None)
    doc = _open_docs.pop(params.get("doc_id"), None)
    if doc is not None:
        doc.close()
    return {"closed": doc is not None}


def get_document(doc_id) -> pymupdf.Document:
    doc = _open_docs.get(doc_id)
    if doc is None:
        raise EngineError("not_open", "That document is no longer open.")
    return doc


def document_snapshot(params: dict) -> dict:
    """Write the document as it is now to a temporary file for the viewer.

    The app reads the file and deletes it straight away. Encryption is kept,
    so a protected file still needs its password in the viewer.
    """
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    password = _passwords.get(doc_id)
    if password:
        # Never put an unprotected copy of a protected file on disk.
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password,
            owner_pw=secrets.token_urlsafe(24), permissions=doc.permissions)
    else:
        data = doc.tobytes(garbage=0)
    folder = os.path.join(recent.data_dir(), "view")
    os.makedirs(folder, exist_ok=True)
    fd, path = tempfile.mkstemp(suffix=".pdf", dir=folder)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return {"path": path}


def _stamp(path: str):
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def document_save(params: dict) -> dict:
    """Save the document to a path, safely.

    The new file is written next to the target under a temporary name, checked
    by opening it again, and only then moved into place, so a failure part-way
    never leaves a broken or half-written file. An existing file is replaced
    only when the interface says the user agreed (overwrite=True), and the
    original is not replaced if another program changed it since it was opened.
    """
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    target = params.get("path")
    if not target or not isinstance(target, str):
        raise EngineError("bad_request", "No file path was given.")
    target = os.path.abspath(target)
    if not target.lower().endswith(".pdf"):
        target += ".pdf"
    folder = os.path.dirname(target)
    if not os.path.isdir(folder):
        raise EngineError("not_found", f"The folder does not exist: {folder}")
    if os.path.exists(target) and not params.get("overwrite"):
        raise EngineError("exists", f"{os.path.basename(target)} already exists.")

    source = _sources.get(doc_id, {})
    if source.get("path") and _same_file(target, source["path"]):
        if _stamp(target) not in (None, source.get("stamp")):
            raise EngineError(
                "changed_on_disk",
                "The original file was changed by another program after it was opened here. "
                "Save under a new name instead so neither version is lost.")

    password = _passwords.get(doc_id)
    fd, tmp = tempfile.mkstemp(prefix=".~", suffix=".pdf.tmp", dir=folder)
    os.close(fd)
    unchanged_source = (_version.get(doc_id, 0) == 0 and source.get("path")
                        and _stamp(source["path"]) == source.get("stamp"))
    try:
        if unchanged_source:
            # Nothing was changed: copy the original byte for byte, so every
            # detail (including its security settings) is kept exactly.
            shutil.copyfile(source["path"], tmp)
        elif password:
            # Keep a protected file protected: the same password opens the copy.
            doc.save(tmp, garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                     user_pw=password, owner_pw=secrets.token_urlsafe(24), permissions=doc.permissions)
        else:
            doc.save(tmp, garbage=1, deflate=True)
        with pymupdf.open(tmp) as check:
            if check.needs_pass and password:
                check.authenticate(password)
            if check.page_count != doc.page_count:
                raise EngineError("save_check_failed", "The saved copy did not check out, so nothing was replaced.")
        os.replace(tmp, target)
    except EngineError:
        _remove_quietly(tmp)
        raise
    except PermissionError:
        _remove_quietly(tmp)
        raise EngineError("cannot_write", f"{os.path.basename(target)} could not be saved. "
                          "It may be open in another program, or the folder is read-only.")
    except Exception as exc:
        _remove_quietly(tmp)
        raise EngineError("cannot_write", f"The file could not be saved ({exc}).")

    _sources[doc_id] = {"path": target, "stamp": _stamp(target)}
    _saved_version[doc_id] = _version.get(doc_id, 0)
    recent.add(target, os.path.basename(target), doc.page_count)
    return {"path": target, "name": os.path.basename(target), "size_bytes": os.path.getsize(target)}


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def convert_options(params: dict) -> dict:
    """Which converters this PC can use."""
    from footes_engine.convert import word_available

    return {"methods": ["pdf2docx"] + (["word"] if word_available() else [])}


def _is_scanned(doc: pymupdf.Document) -> bool:
    """True when no page has real text (pictures of pages only)."""
    sample = range(min(doc.page_count, 10))
    return not any(doc[i].get_text("text").strip() for i in sample)


def convert_start(params: dict) -> dict:
    """Start converting an open document to Word. Returns at once with a job id."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    method = params.get("method", "pdf2docx")
    if method not in convert_options({})["methods"]:
        raise EngineError("bad_request", "That conversion method is not available on this PC.")
    out = params.get("path")
    if not out or not isinstance(out, str):
        raise EngineError("bad_request", "No output file was given.")
    out = os.path.abspath(out)
    if not out.lower().endswith(".docx"):
        out += ".docx"
    if not os.path.isdir(os.path.dirname(out)):
        raise EngineError("not_found", f"The folder does not exist: {os.path.dirname(out)}")
    if os.path.exists(out) and not params.get("overwrite"):
        raise EngineError("exists", f"{os.path.basename(out)} already exists.")
    scanned = _is_scanned(doc)
    # The worker reads the document as it is now (with any edits), from a protected copy.
    snap = document_snapshot({"doc_id": doc_id})["path"]

    def cleanup():
        # The viewer copy always goes; a half-written Word file goes if the job didn't finish.
        _remove_quietly(snap)
        folder, stem = os.path.dirname(out), os.path.splitext(os.path.basename(out))[0]
        for name in os.listdir(folder):
            if name.startswith(f".~{stem}.") and name.endswith(".docx.tmp"):
                _remove_quietly(os.path.join(folder, name))

    job = jobs.start("convert", [snap, out, method], _passwords.get(doc_id, ""), cleanup)
    return {**job.status(), "scanned": scanned}


def job_status(params: dict) -> dict:
    job = jobs.get(params.get("job_id"))
    if job is None:
        raise EngineError("not_found", "That job is not known.")
    return job.status()


def job_cancel(params: dict) -> dict:
    job = jobs.get(params.get("job_id"))
    if job is None:
        raise EngineError("not_found", "That job is not known.")
    job.cancel()
    return job.status()


# ---------------------------------------------------------------- editing

def _page(doc: pymupdf.Document, params: dict) -> pymupdf.Page:
    n = params.get("page")
    if not isinstance(n, int) or not 0 <= n < doc.page_count:
        raise EngineError("bad_request", "No such page.")
    return doc[n]


def _edit_state(doc_id: str) -> dict:
    doc = _open_docs[doc_id]
    return {
        "can_undo": bool(_undo.get(doc_id)),
        "can_redo": bool(_redo.get(doc_id)),
        "unsaved": _version.get(doc_id, 0) != _saved_version.get(doc_id, 0),
        "page_count": doc.page_count,
    }


def _reopen(doc_id: str, data: bytes) -> None:
    doc = pymupdf.open(stream=data, filetype="pdf")
    if doc.needs_pass and _passwords.get(doc_id):
        doc.authenticate(_passwords[doc_id])
    _open_docs[doc_id].close()
    _open_docs[doc_id] = doc


def edit_line_at(params: dict) -> dict:
    """The text line under a point the user clicked. The point is in PDF units as
    the viewer reports them (origin bottom-left); the reply gives the line's box the same way."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    reason = editing.check_can_edit(doc)
    if reason:
        raise EngineError("cannot_edit", reason)
    if not editing.has_text_layer(page):
        raise EngineError("no_text", "This page is a picture (for example a scan), so it has no text to edit.")
    m = page.transformation_matrix
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * m
    line = editing.line_at(page, point)
    if line is None:
        return {"found": False}
    box = pymupdf.Rect(line["bbox"])
    pdf_box = (box * ~m).normalize()
    span = line["spans"][0]
    return {
        "found": True,
        "text": editing._line_text(line),
        "bbox": list(box),
        "pdf_rect": [pdf_box.x0, pdf_box.y0, pdf_box.x1, pdf_box.y1],
        "size": line["size"],
        "font": fonts.real_name(span["font"], None),
        "bold": bool(line["bold"]),
        "color": "#%06x" % span["color"],
    }


def edit_paragraph_at(params: dict) -> dict:
    """The paragraph under a clicked point (PDF units, origin bottom-left), for the paragraph editor."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    reason = editing.check_can_edit(doc)
    if reason:
        raise EngineError("cannot_edit", reason)
    if not editing.has_text_layer(page):
        raise EngineError("no_text", "This page is a picture (for example a scan), so it has no text to edit.")
    m = page.transformation_matrix
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * m
    para = editing.paragraph_at(page, point)
    if para is None:
        return {"found": False}
    box = pymupdf.Rect(para["bbox"])
    pdf_box = (box * ~m).normalize()
    first = para["lines"][0]
    span = first["spans"][0]
    return {
        "found": True,
        "text": para["text"],
        "bbox": list(box),
        "pdf_rect": [pdf_box.x0, pdf_box.y0, pdf_box.x1, pdf_box.y1],
        "lines": len(para["lines"]),
        "size": first["size"],
        "bold": bool(first["bold"]),
        "color": "#%06x" % span["color"],
    }


def edit_replace_paragraph(params: dict) -> dict:
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    old, new = params.get("old"), params.get("new")
    if not isinstance(old, str) or not isinstance(new, str):
        raise EngineError("bad_request", "Old and new text are needed.")
    before = doc.tobytes()
    result = _run_edit(doc_id, before, lambda: editing.replace_paragraph(doc, page.number, params.get("bbox"), old, new))
    return _finish_edit(doc_id, before, result)


def _run_edit(doc_id: str, before: bytes, action):
    """Run a text edit; if it fails part-way, put the document back exactly as it was."""
    try:
        return action()
    except editing.CascadeError as exc:
        _reopen(doc_id, before)
        return editing.EditResult("overflow", "paragraph", warnings=[
            f"The text no longer fits and the content below could not be carried on to the following pages ({exc}). "
            "Nothing was changed."])
    except Exception as exc:
        _reopen(doc_id, before)
        raise EngineError("edit_failed", f"The edit could not be made ({exc}). Nothing was changed.")


def _finish_edit(doc_id: str, before: bytes, result) -> dict:
    if result.method == "none":
        return {"status": "unchanged", **_edit_state(doc_id)}
    if not result.applied:
        _reopen(doc_id, before)  # leave no half-made change behind
        return {"status": result.status, "warnings": result.warnings, **_edit_state(doc_id)}
    history = _undo.setdefault(doc_id, [])
    history.append(before)
    del history[:-UNDO_LIMIT]
    _redo[doc_id] = []
    _version[doc_id] = _version.get(doc_id, 0) + 1
    return {"status": result.status, "warnings": result.warnings, "fonts": result.fonts_used,
            **_edit_state(doc_id)}


def edit_replace_line(params: dict) -> dict:
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    old, new = params.get("old"), params.get("new")
    if not isinstance(old, str) or not isinstance(new, str):
        raise EngineError("bad_request", "Old and new text are needed.")
    before = doc.tobytes()
    result = _run_edit(doc_id, before, lambda: editing.replace_in_line(doc, page.number, params.get("bbox"), old, new))
    if result.method == "none":
        return {"status": "unchanged", **_edit_state(doc_id)}
    if not result.applied:
        _reopen(doc_id, before)  # leave no half-made change behind
        return {"status": result.status, "warnings": result.warnings, **_edit_state(doc_id)}
    history = _undo.setdefault(doc_id, [])
    history.append(before)
    del history[:-UNDO_LIMIT]
    _redo[doc_id] = []
    _version[doc_id] = _version.get(doc_id, 0) + 1
    return {"status": result.status, "warnings": result.warnings, "fonts": result.fonts_used,
            **_edit_state(doc_id)}


def edit_undo(params: dict) -> dict:
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    if _undo.get(doc_id):
        _redo.setdefault(doc_id, []).append(doc.tobytes())
        _reopen(doc_id, _undo[doc_id].pop())
        _version[doc_id] = _version.get(doc_id, 0) + 1
    return _edit_state(doc_id)


def edit_redo(params: dict) -> dict:
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    if _redo.get(doc_id):
        _undo.setdefault(doc_id, []).append(doc.tobytes())
        _reopen(doc_id, _redo[doc_id].pop())
        _version[doc_id] = _version.get(doc_id, 0) + 1
    return _edit_state(doc_id)


# ---------------------------------------------------------------- page organisation

def _page_list(doc: pymupdf.Document, params: dict) -> list[int]:
    pages = params.get("pages")
    if not isinstance(pages, list) or not pages:
        raise EngineError("bad_request", "No pages were chosen.")
    if not all(isinstance(n, int) and 0 <= n < doc.page_count for n in pages):
        raise EngineError("bad_request", "One of the chosen pages does not exist.")
    return sorted(set(pages))


def _change(doc_id: str, action) -> dict:
    """Run a change to the document with undo, refusing if the file forbids changes."""
    doc = get_document(doc_id)
    reason = editing.check_can_edit(doc)
    if reason:
        raise EngineError("cannot_edit", reason)
    before = doc.tobytes()
    try:
        extra = action(doc) or {}
    except EngineError:
        _reopen(doc_id, before)
        raise
    except Exception as exc:
        _reopen(doc_id, before)
        raise EngineError("change_failed", f"The pages could not be changed ({exc}). Nothing was changed.")
    history = _undo.setdefault(doc_id, [])
    history.append(before)
    del history[:-UNDO_LIMIT]
    _redo[doc_id] = []
    _version[doc_id] = _version.get(doc_id, 0) + 1
    return {**extra, **_edit_state(doc_id)}


def pages_rotate(params: dict) -> dict:
    angle = params.get("angle")
    if angle not in (90, -90, 180):
        raise EngineError("bad_request", "Pages turn by 90, -90 or 180 degrees.")

    def action(doc):
        for n in _page_list(doc, params):
            doc[n].set_rotation((doc[n].rotation + angle) % 360)
    return _change(params.get("doc_id"), action)


def pages_delete(params: dict) -> dict:
    def action(doc):
        pages = _page_list(doc, params)
        if len(pages) >= doc.page_count:
            raise EngineError("bad_request", "A PDF needs at least one page, so not every page can be deleted.")
        doc.delete_pages(pages)
    return _change(params.get("doc_id"), action)


def pages_move(params: dict) -> dict:
    """Move the chosen pages so they sit before page `to` (0-based; page_count = at the end)."""
    def action(doc):
        pages = _page_list(doc, params)
        to = params.get("to")
        if not isinstance(to, int) or not 0 <= to <= doc.page_count:
            raise EngineError("bad_request", "No such place to move the pages to.")
        rest = [n for n in range(doc.page_count) if n not in pages]
        at = len([n for n in rest if n < to])
        order = rest[:at] + pages + rest[at:]
        if order != list(range(doc.page_count)):
            doc.select(order)
        return {"first": at}
    return _change(params.get("doc_id"), action)


def pages_insert_blank(params: dict) -> dict:
    """Insert an empty page at position `at`, the same size as its neighbour."""
    def action(doc):
        at = params.get("at")
        if not isinstance(at, int) or not 0 <= at <= doc.page_count:
            raise EngineError("bad_request", "No such place to insert a page.")
        model = doc[min(at, doc.page_count - 1)].rect
        doc.new_page(pno=at, width=model.width, height=model.height)
        return {"first": at}
    return _change(params.get("doc_id"), action)


def pages_insert_file(params: dict) -> dict:
    """Insert all pages of another PDF at position `at`."""
    def action(doc):
        at = params.get("at")
        if not isinstance(at, int) or not 0 <= at <= doc.page_count:
            raise EngineError("bad_request", "No such place to insert pages.")
        src, info = _load(params.get("path"), params.get("password"))
        try:
            if info["needs_password"]:
                raise EngineError("needs_password", f"{info['name']} is protected; open it first to give its password.")
            doc.insert_pdf(src, start_at=at)
            return {"first": at, "count": src.page_count}
        finally:
            src.close()
    return _change(params.get("doc_id"), action)


def _image_box(page, params, key="rect"):
    box = params.get(key)
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
        raise EngineError("bad_request", "No place on the page was given for the picture.")
    m = page.transformation_matrix
    return pymupdf.Rect(pymupdf.Point(box[0], box[1]) * m, pymupdf.Point(box[2], box[3]) * m).normalize()


def _viewer_rect(page, rect) -> list:
    r = (pymupdf.Rect(rect) * ~page.transformation_matrix).normalize()
    return [r.x0, r.y0, r.x1, r.y1]


def _read_picture(params) -> tuple[bytes, int, int]:
    try:
        path = images.check_path(params.get("path"))
        return images.load_picture(path, bool(params.get("clear_white")))
    except ValueError as exc:
        raise EngineError("bad_image", str(exc))
    except Exception:
        raise EngineError("bad_image", "That file couldn't be read as a picture.")


def images_preview(params: dict) -> dict:
    """A small copy of a picture file to show while the user places it."""
    png, w, h = _read_picture(params)
    data, _, _ = images.preview(png)
    return {"png_base64": data, "width": w, "height": h}


def images_insert(params: dict) -> dict:
    """Put a picture (such as a signature) on a page, inside a box given in the viewer's PDF points
    [x0, y0, x1, y1]. With clear_white, white paper around the picture becomes see-through. With
    exact, the picture fills the box (the user sized it); otherwise it keeps its shape, centred."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    target = _image_box(page, params)
    png, w, h = _read_picture(params)

    def action(d):
        p = d[page.number]
        try:
            rect = images.stretch(p, target, png) if params.get("exact") else images.place(p, target, png, w, h)
        except ValueError as exc:
            raise EngineError("bad_request", str(exc))
        return {"pdf_rect": _viewer_rect(p, rect)}
    return _change(doc_id, action)


def _find_image(page, params):
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * page.transformation_matrix
    return images.image_at(page, point)


def images_at(params: dict) -> dict:
    """The picture under a point (viewer PDF points), with a preview, so it can be moved."""
    doc = get_document(params.get("doc_id"))
    page = _page(doc, params)
    info = _find_image(page, params)
    if info is None:
        return {"found": False}
    try:
        data, w, h = images.picture_bytes(doc, info)
    except ValueError as exc:
        return {"found": False, "reason": str(exc)}
    preview, _, _ = images.preview(data)
    return {"found": True, "pdf_rect": _viewer_rect(page, info["bbox"]), "png_base64": preview,
            "width": w, "height": h}


def images_move(params: dict) -> dict:
    """Move or resize the picture under point (x, y) into the box `rect` (viewer PDF points)."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    target = _image_box(page, params)

    def action(d):
        p = d[page.number]
        info = _find_image(p, params)
        if info is None:
            raise EngineError("not_found", "The picture is no longer there. Click it again.")
        try:
            data, _, _ = images.picture_bytes(d, info)
            images.remove(p, info)
            rect = images.stretch(p, target, data)
        except ValueError as exc:
            raise EngineError("bad_request", str(exc))
        return {"pdf_rect": _viewer_rect(p, rect)}
    return _change(doc_id, action)


def text_style_at(params: dict) -> dict:
    """The font, size and colour new text at a point (viewer PDF points) would get."""
    doc = get_document(params.get("doc_id"))
    page = _page(doc, params)
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * page.transformation_matrix
    span = editing.nearest_span(page, point)
    return {"font": editing.font_label(page, span), "size": round(span["size"], 1),
            "color": "#%06x" % span["color"], "bold": bool(span["flags"] & 16),
            "matched": bool(span.get("text"))}


def text_add(params: dict) -> dict:
    """Add text with its top-left corner at (x, y) in viewer PDF points."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    text = params.get("text")
    if not isinstance(text, str):
        raise EngineError("bad_request", "No text was given.")
    try:
        size = float(params.get("size", 11))
    except (TypeError, ValueError):
        size = 11.0
    if not 3 <= size <= 200:
        raise EngineError("bad_request", "Choose a text size between 3 and 200.")
    bold = params.get("bold")
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * page.transformation_matrix
    before = doc.tobytes()
    result = _run_edit(doc_id, before, lambda: editing.add_text(doc, page.number, point, text, size,
                                                                 bold if isinstance(bold, bool) else None))
    out = _finish_edit(doc_id, before, result)
    if result.applied and result.region is not None:
        out["pdf_rect"] = _viewer_rect(page, result.region)
    return out


def text_block_at(params: dict) -> dict:
    """The block of text under a point (viewer PDF points), so it can be moved."""
    doc = get_document(params.get("doc_id"))
    page = _page(doc, params)
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * page.transformation_matrix
    block = editing.block_at(page, point)
    if block is None:
        return {"found": False}
    text = "\n".join(editing._line_text(l) for l in block["lines"])
    return {"found": True, "pdf_rect": _viewer_rect(page, block["bbox"]), "text": text}


def text_move(params: dict) -> dict:
    """Move the block of text under (x, y) by (dx, dy), all in viewer PDF points (y goes up)."""
    doc_id = params.get("doc_id")
    doc = get_document(doc_id)
    page = _page(doc, params)
    m = page.transformation_matrix
    point = pymupdf.Point(float(params.get("x", 0)), float(params.get("y", 0))) * m
    moved = pymupdf.Point(float(params.get("x", 0)) + float(params.get("dx", 0)),
                          float(params.get("y", 0)) + float(params.get("dy", 0))) * m
    delta = moved - point
    before = doc.tobytes()
    result = _run_edit(doc_id, before, lambda: editing.move_block_at(doc, page.number, point, delta.x, delta.y))
    return _finish_edit(doc_id, before, result)


def pages_extract(params: dict) -> dict:
    """Save the chosen pages as a new PDF. The open document is not changed."""
    doc = get_document(params.get("doc_id"))
    pages = _page_list(doc, params)
    out = params.get("path")
    if not out or not isinstance(out, str):
        raise EngineError("bad_request", "No file path was given.")
    out = os.path.abspath(out)
    if not out.lower().endswith(".pdf"):
        out += ".pdf"
    if os.path.exists(out) and not params.get("overwrite"):
        raise EngineError("exists", f"{os.path.basename(out)} already exists.")
    if editing.check_can_edit(doc):
        raise EngineError("cannot_edit", "This file's security settings don't allow taking pages out of it.")
    new = pymupdf.open()
    for n in pages:
        new.insert_pdf(doc, from_page=n, to_page=n)
    fd, tmp = tempfile.mkstemp(prefix=".~", suffix=".pdf.tmp", dir=os.path.dirname(out))
    os.close(fd)
    try:
        new.save(tmp, garbage=3, deflate=True)
        os.replace(tmp, out)
    finally:
        new.close()
        _remove_quietly(tmp)
    return {"path": out, "name": os.path.basename(out), "pages": len(pages)}


def edit_state(params: dict) -> dict:
    doc_id = params.get("doc_id")
    get_document(doc_id)
    return _edit_state(doc_id)


def settings_get(params: dict) -> dict:
    return settings.load()


def settings_set(params: dict) -> dict:
    try:
        return settings.update(params.get("values") or {})
    except ValueError as exc:
        raise EngineError("bad_request", str(exc))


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
    "document.snapshot": document_snapshot,
    "document.save": document_save,
    "convert.options": convert_options,
    "convert.start": convert_start,
    "job.status": job_status,
    "job.cancel": job_cancel,
    "edit.line_at": edit_line_at,
    "edit.replace_line": edit_replace_line,
    "edit.paragraph_at": edit_paragraph_at,
    "edit.replace_paragraph": edit_replace_paragraph,
    "edit.undo": edit_undo,
    "edit.redo": edit_redo,
    "edit.state": edit_state,
    "pages.rotate": pages_rotate,
    "pages.delete": pages_delete,
    "pages.move": pages_move,
    "pages.insert_blank": pages_insert_blank,
    "pages.insert_file": pages_insert_file,
    "pages.extract": pages_extract,
    "images.insert": images_insert,
    "images.preview": images_preview,
    "images.at": images_at,
    "images.move": images_move,
    "text.style_at": text_style_at,
    "text.add": text_add,
    "text.block_at": text_block_at,
    "text.move": text_move,
    "document.from_pictures": document_from_pictures,
    "settings.get": settings_get,
    "settings.set": settings_set,
    "recent.list": recent_list,
    "recent.remove": recent_remove,
    "recent.clear": recent_clear,
}
