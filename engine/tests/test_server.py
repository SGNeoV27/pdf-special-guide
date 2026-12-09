"""Engine tests: the request loop and each request, run as a real subprocess."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CORPUS = ROOT / "poc" / "corpus" / "public"


class Engine:
    def __init__(self, data_dir):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "footes_engine", "--data-dir", str(data_dir)], cwd=ROOT / "engine",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.ready = json.loads(self.proc.stdout.readline())
        self.next_id = 0

    def raw(self, line: str) -> dict:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, method: str, **params) -> dict:
        self.next_id += 1
        reply = self.raw(json.dumps({"id": self.next_id, "method": method, "params": params}))
        assert reply["id"] == self.next_id
        return reply

    def close(self):
        reply = self.call("shutdown")
        assert reply["result"]["stopping"] is True
        assert self.proc.wait(timeout=10) == 0


@pytest.fixture
def engine(tmp_path):
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def test_ready_event(engine):
    assert engine.ready["event"] == "ready"


def test_ping_and_version(engine):
    assert engine.call("ping")["result"] == {"pong": True}
    v = engine.call("version")["result"]
    assert v["engine"] and v["pymupdf"]


def test_document_info(engine):
    r = engine.call("document.info", path=str(CORPUS / "lorem-4-pages.pdf"))["result"]
    assert r["page_count"] == 4
    assert r["needs_password"] is False and r["can_modify"] is True


def test_protected_file(engine):
    path = str(CORPUS / "protected.pdf")
    locked = engine.call("document.info", path=path)["result"]
    assert locked["needs_password"] is True and "page_count" not in locked
    assert engine.call("document.info", path=path, password="wrong")["error"]["code"] == "wrong_password"
    opened = engine.call("document.info", path=path, password="open-sesame")["result"]
    assert opened["page_count"] >= 1
    assert opened["can_modify"] is False  # user password only: editing needs the owner password


def test_errors_keep_engine_running(engine, tmp_path):
    assert engine.call("document.info", path=str(tmp_path / "missing.pdf"))["error"]["code"] == "not_found"
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"not a pdf at all")
    assert engine.call("document.info", path=str(junk))["error"]["code"] == "not_a_pdf"
    assert engine.call("no.such.thing")["error"]["code"] == "unknown_method"
    assert engine.raw("{not json")["error"]["code"] == "bad_json"
    assert engine.call("ping")["result"]["pong"] is True


def test_non_ascii_path(engine, tmp_path):
    src = (CORPUS / "lorem-2-pages.pdf").read_bytes()
    odd = tmp_path / "Café – résumé £.pdf"
    odd.write_bytes(src)
    r = engine.call("document.info", path=str(odd))["result"]
    assert r["name"] == odd.name and r["page_count"] == 2


def test_open_and_close(engine):
    r = engine.call("document.open", path=str(CORPUS / "lorem-6-pages.pdf"))["result"]
    assert r["doc_id"] and r["page_count"] == 6
    assert engine.call("document.close", doc_id=r["doc_id"])["result"]["closed"] is True
    assert engine.call("document.close", doc_id=r["doc_id"])["result"]["closed"] is False


def test_open_does_not_lock_the_file(engine, tmp_path):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes((CORPUS / "lorem-2-pages.pdf").read_bytes())
    engine.call("document.open", path=str(copy))
    copy.unlink()  # fails on Windows if the engine held the file open
    assert not copy.exists()


def test_locked_file_is_not_kept_open(engine):
    r = engine.call("document.open", path=str(CORPUS / "protected.pdf"))["result"]
    assert r["needs_password"] is True and "doc_id" not in r
    r = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]
    assert r["doc_id"]


def test_recent_files(engine, tmp_path):
    a = tmp_path / "a.pdf"
    a.write_bytes((CORPUS / "lorem-2-pages.pdf").read_bytes())
    b = CORPUS / "lorem-4-pages.pdf"
    engine.call("document.open", path=str(a))
    engine.call("document.open", path=str(b))
    engine.call("document.open", path=str(a))  # opening again moves it to the top, once
    files = engine.call("recent.list")["result"]["files"]
    assert [f["name"] for f in files] == ["a.pdf", "lorem-4-pages.pdf"]
    a.unlink()
    files = engine.call("recent.list")["result"]["files"]
    assert files[0]["exists"] is False and files[1]["exists"] is True
    engine.call("recent.remove", path=str(a))
    assert [f["name"] for f in engine.call("recent.list")["result"]["files"]] == ["lorem-4-pages.pdf"]
    engine.call("recent.clear")
    assert engine.call("recent.list")["result"]["files"] == []


def test_recent_list_survives_restart(tmp_path):
    first = Engine(tmp_path / "data")
    first.call("document.open", path=str(CORPUS / "lorem-2-pages.pdf"))
    first.close()
    second = Engine(tmp_path / "data")
    assert [f["name"] for f in second.call("recent.list")["result"]["files"]] == ["lorem-2-pages.pdf"]
    second.close()


def test_snapshot_for_viewer(engine):
    import pymupdf

    r = engine.call("document.open", path=str(CORPUS / "lorem-4-pages.pdf"))["result"]
    snap = pathlib.Path(engine.call("document.snapshot", doc_id=r["doc_id"])["result"]["path"])
    with pymupdf.open(snap) as doc:
        assert doc.page_count == 4
    snap.unlink()
    assert engine.call("document.snapshot", doc_id="nope")["error"]["code"] == "not_open"


def test_snapshot_of_protected_file_stays_protected(engine):
    import pymupdf

    r = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]
    snap = pathlib.Path(engine.call("document.snapshot", doc_id=r["doc_id"])["result"]["path"])
    with pymupdf.open(snap) as doc:
        assert doc.needs_pass
        assert doc.authenticate("open-sesame")
        assert doc.page_count >= 1
        assert not doc.permissions & pymupdf.PDF_PERM_MODIFY
    snap.unlink()


def _open_copy(engine, tmp_path, name="orig.pdf", source="lorem-4-pages.pdf"):
    path = tmp_path / name
    path.write_bytes((CORPUS / source).read_bytes())
    return path, engine.call("document.open", path=str(path))["result"]["doc_id"]


def test_save_as_new_file(engine, tmp_path):
    import pymupdf

    orig, doc_id = _open_copy(engine, tmp_path)
    before = orig.read_bytes()
    r = engine.call("document.save", doc_id=doc_id, path=str(tmp_path / "copy"))["result"]
    assert r["name"] == "copy.pdf"
    with pymupdf.open(tmp_path / "copy.pdf") as doc:
        assert doc.page_count == 4
    assert orig.read_bytes() == before  # the original is untouched
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".~")]  # no temp files left


def test_save_never_overwrites_without_permission(engine, tmp_path):
    orig, doc_id = _open_copy(engine, tmp_path)
    other = tmp_path / "other.pdf"
    other.write_bytes(b"keep me")
    assert engine.call("document.save", doc_id=doc_id, path=str(other))["error"]["code"] == "exists"
    assert other.read_bytes() == b"keep me"
    assert engine.call("document.save", doc_id=doc_id, path=str(orig))["error"]["code"] == "exists"
    assert "result" in engine.call("document.save", doc_id=doc_id, path=str(other), overwrite=True)


def test_save_refuses_if_original_changed_elsewhere(engine, tmp_path):
    import os, time

    orig, doc_id = _open_copy(engine, tmp_path)
    time.sleep(0.05)
    orig.write_bytes(orig.read_bytes() + b"\n% changed by another program\n")
    os.utime(orig, None)
    r = engine.call("document.save", doc_id=doc_id, path=str(orig), overwrite=True)
    assert r["error"]["code"] == "changed_on_disk"
    assert orig.read_bytes().endswith(b"% changed by another program\n")


def test_save_over_original_when_agreed(engine, tmp_path):
    orig, doc_id = _open_copy(engine, tmp_path)
    assert "result" in engine.call("document.save", doc_id=doc_id, path=str(orig), overwrite=True)
    # A second save to the same place is fine: the engine knows the file is its own now.
    assert "result" in engine.call("document.save", doc_id=doc_id, path=str(orig), overwrite=True)


def test_saved_protected_file_stays_protected(engine, tmp_path):
    import pymupdf

    r = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]
    out = tmp_path / "copy.pdf"
    assert "result" in engine.call("document.save", doc_id=r["doc_id"], path=str(out))
    with pymupdf.open(out) as doc:
        assert doc.needs_pass and doc.authenticate("open-sesame")


def test_save_to_missing_folder(engine, tmp_path):
    _, doc_id = _open_copy(engine, tmp_path)
    r = engine.call("document.save", doc_id=doc_id, path=str(tmp_path / "nope" / "x.pdf"))
    assert r["error"]["code"] == "not_found"


def test_unchanged_copy_is_byte_for_byte(engine, tmp_path):
    r = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]
    out = tmp_path / "copy.pdf"
    engine.call("document.save", doc_id=r["doc_id"], path=str(out))
    assert out.read_bytes() == (CORPUS / "protected.pdf").read_bytes()


def test_settings(engine, tmp_path):
    assert engine.call("settings.get")["result"] == {"theme": "system", "check_for_updates": True}
    r = engine.call("settings.set", values={"theme": "dark"})["result"]
    assert r["theme"] == "dark"
    assert engine.call("settings.get")["result"]["theme"] == "dark"
    assert engine.call("settings.set", values={"theme": "purple"})["error"]["code"] == "bad_request"
    assert engine.call("settings.set", values={"nonsense": 1})["error"]["code"] == "bad_request"
    (tmp_path / "data" / "settings.json").write_text("{ broken")
    assert engine.call("settings.get")["result"]["theme"] == "system"  # damaged file: defaults


def _wait_job(engine, job_id, timeout=300):
    import time

    seen = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = engine.call("job.status", job_id=job_id)["result"]
        seen.append(st["progress"])
        if st["state"] != "running":
            return st, seen
        time.sleep(0.3)
    raise AssertionError("job did not finish")


def test_convert_to_word(engine, tmp_path):
    import zipfile

    assert "pdf2docx" in engine.call("convert.options")["result"]["methods"]
    doc_id = engine.call("document.open", path=str(CORPUS / "financial-report.pdf"))["result"]["doc_id"]
    out = tmp_path / "report.docx"
    start = engine.call("convert.start", doc_id=doc_id, path=str(out))["result"]
    assert start["state"] == "running" and start["scanned"] is False
    st, seen = _wait_job(engine, start["job_id"])
    assert st["state"] == "done", st
    assert st["result"]["path"] == str(out)
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode()
    assert "Financial Performance Report" in xml and "<w:tbl>" in xml
    assert max(seen) == 1.0
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".~")]
    assert not list((tmp_path / "data" / "view").iterdir())  # the viewer copy is cleaned up


def test_convert_refuses_to_overwrite(engine, tmp_path):
    doc_id = engine.call("document.open", path=str(CORPUS / "lorem-2-pages.pdf"))["result"]["doc_id"]
    out = tmp_path / "x.docx"
    out.write_bytes(b"mine")
    assert engine.call("convert.start", doc_id=doc_id, path=str(out))["error"]["code"] == "exists"
    assert out.read_bytes() == b"mine"


def test_convert_protected_file(engine, tmp_path):
    doc_id = engine.call("document.open", path=str(CORPUS / "protected.pdf"),
                         password="open-sesame")["result"]["doc_id"]
    out = tmp_path / "p.docx"
    st, _ = _wait_job(engine, engine.call("convert.start", doc_id=doc_id, path=str(out))["result"]["job_id"])
    assert st["state"] == "done", st
    assert out.stat().st_size > 0


def test_convert_cancel(engine, tmp_path):
    doc_id = engine.call("document.open", path=str(CORPUS / "large-160-pages.pdf"))["result"]["doc_id"]
    out = tmp_path / "big.docx"
    job = engine.call("convert.start", doc_id=doc_id, path=str(out))["result"]["job_id"]
    import time

    time.sleep(2)  # let it get going
    st = engine.call("job.cancel", job_id=job)["result"]
    assert st["state"] == "cancelled"
    time.sleep(1)
    assert not out.exists()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".~")]


def test_scanned_file_is_flagged(engine, tmp_path):
    doc_id = engine.call("document.open", path=str(CORPUS / "scanned.pdf"))["result"]["doc_id"]
    r = engine.call("convert.start", doc_id=doc_id, path=str(tmp_path / "s.docx"))["result"]
    assert r["scanned"] is True
    engine.call("job.cancel", job_id=r["job_id"])


def _first_body_line(path):
    """A body text line on page 1, as the viewer would report a click on it (PDF units)."""
    import pymupdf

    with pymupdf.open(path) as doc:
        page = doc[0]
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                text = "".join(s["text"] for s in l["spans"])
                if text.startswith("Lorem ipsum dolor"):
                    r = pymupdf.Rect(l["bbox"])
                    p = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2) * ~page.transformation_matrix
                    return text, p
    raise AssertionError("no body line")


def test_edit_line_undo_redo_and_save(engine, tmp_path):
    import pymupdf

    path, doc_id = _open_copy(engine, tmp_path, source="lorem-2-pages.pdf")
    text, p = _first_body_line(path)
    line = engine.call("edit.line_at", doc_id=doc_id, page=0, x=p.x, y=p.y)["result"]
    assert line["found"] and line["text"] == text
    new = text.replace("Lorem ipsum", "Footes ipsum", 1)
    r = engine.call("edit.replace_line", doc_id=doc_id, page=0, bbox=line["bbox"], old=text, new=new)["result"]
    assert r["status"] in ("ok", "reflowed") and r["can_undo"] and r["unsaved"]

    out = tmp_path / "edited.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as d:
        assert "Footes ipsum" in d[0].get_text()
    assert engine.call("edit.state", doc_id=doc_id)["result"]["unsaved"] is False

    u = engine.call("edit.undo", doc_id=doc_id)["result"]
    assert u["can_redo"] and not u["can_undo"] and u["unsaved"]
    snap = pathlib.Path(engine.call("document.snapshot", doc_id=doc_id)["result"]["path"])
    with pymupdf.open(snap) as d:
        assert "Footes ipsum" not in d[0].get_text()
    engine.call("edit.redo", doc_id=doc_id)
    snap = pathlib.Path(engine.call("document.snapshot", doc_id=doc_id)["result"]["path"])
    with pymupdf.open(snap) as d:
        assert "Footes ipsum" in d[0].get_text()


def test_undone_document_is_not_saved_as_the_original_bytes(engine, tmp_path):
    import pymupdf

    path, doc_id = _open_copy(engine, tmp_path, source="lorem-2-pages.pdf")
    text, p = _first_body_line(path)
    line = engine.call("edit.line_at", doc_id=doc_id, page=0, x=p.x, y=p.y)["result"]
    for word in ("First", "Second"):
        cur = engine.call("edit.line_at", doc_id=doc_id, page=0, x=p.x, y=p.y)["result"]
        engine.call("edit.replace_line", doc_id=doc_id, page=0, bbox=cur["bbox"], old=cur["text"],
                    new=cur["text"].replace(cur["text"].split()[0], word, 1))
    engine.call("edit.undo", doc_id=doc_id)  # back to "First", which is still a change
    out = tmp_path / "out.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as d:
        assert "First ipsum" in d[0].get_text()
    assert line["text"] == text


def test_stale_line_is_refused(engine, tmp_path):
    path, doc_id = _open_copy(engine, tmp_path, source="lorem-2-pages.pdf")
    text, p = _first_body_line(path)
    line = engine.call("edit.line_at", doc_id=doc_id, page=0, x=p.x, y=p.y)["result"]
    r = engine.call("edit.replace_line", doc_id=doc_id, page=0, bbox=line["bbox"], old="something else",
                    new="x")["result"]
    assert r["status"] == "not_found" and r["can_undo"] is False


def test_edit_refused_on_scans_and_locked_files(engine):
    doc_id = engine.call("document.open", path=str(CORPUS / "scanned.pdf"))["result"]["doc_id"]
    assert engine.call("edit.line_at", doc_id=doc_id, page=0, x=100, y=500)["error"]["code"] == "no_text"
    doc_id = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]["doc_id"]
    assert engine.call("edit.line_at", doc_id=doc_id, page=0, x=100, y=500)["error"]["code"] == "cannot_edit"


def _texts(engine, doc_id):
    """First words of each page, to follow pages around."""
    import pymupdf

    snap = pathlib.Path(engine.call("document.snapshot", doc_id=doc_id)["result"]["path"])
    with pymupdf.open(snap) as d:
        out = [(p.get_text().split() or ["<blank>"])[0:3] for p in d], [p.rotation for p in d]
    snap.unlink()
    return out


def _numbered_pdf(tmp_path, n=5, name="pages.pdf"):
    import pymupdf

    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 72), f"Page {i + 1} marker")
    path = tmp_path / name
    doc.save(path)
    return path


def test_page_organisation(engine, tmp_path):
    path = _numbered_pdf(tmp_path)
    doc_id = engine.call("document.open", path=str(path))["result"]["doc_id"]
    first = lambda: [t[1] for t in _texts(engine, doc_id)[0]]

    r = engine.call("pages.move", doc_id=doc_id, pages=[3, 4], to=0)["result"]
    assert first() == ["4", "5", "1", "2", "3"] and r["can_undo"]
    engine.call("pages.move", doc_id=doc_id, pages=[0], to=5)
    assert first() == ["5", "1", "2", "3", "4"]
    engine.call("pages.delete", doc_id=doc_id, pages=[0, 2])
    assert first() == ["1", "3", "4"]
    assert engine.call("pages.delete", doc_id=doc_id, pages=[0, 1, 2])["error"]["code"] == "bad_request"
    engine.call("pages.rotate", doc_id=doc_id, pages=[1], angle=90)
    assert _texts(engine, doc_id)[1] == [0, 90, 0]
    r = engine.call("pages.insert_blank", doc_id=doc_id, at=1)["result"]
    assert r["page_count"] == 4 and _texts(engine, doc_id)[0][1] == ["<blank>"]
    other = _numbered_pdf(tmp_path, 2, "other.pdf")
    r = engine.call("pages.insert_file", doc_id=doc_id, path=str(other), at=4)["result"]
    assert r["page_count"] == 6 and r["count"] == 2
    for _ in range(5):
        engine.call("edit.undo", doc_id=doc_id)
    assert first() == ["4", "5", "1", "2", "3"]  # back to just after the first move


def test_extract_pages(engine, tmp_path):
    import pymupdf

    path = _numbered_pdf(tmp_path)
    doc_id = engine.call("document.open", path=str(path))["result"]["doc_id"]
    out = tmp_path / "two.pdf"
    r = engine.call("pages.extract", doc_id=doc_id, pages=[4, 1], path=str(out))["result"]
    assert r["pages"] == 2
    with pymupdf.open(out) as d:
        assert [p.get_text().split()[1] for p in d] == ["2", "5"]
    assert engine.call("edit.state", doc_id=doc_id)["result"]["unsaved"] is False


def test_pages_refused_when_locked(engine):
    doc_id = engine.call("document.open", path=str(CORPUS / "protected.pdf"), password="open-sesame")["result"]["doc_id"]
    assert engine.call("pages.rotate", doc_id=doc_id, pages=[0], angle=90)["error"]["code"] == "cannot_edit"


def _signature_png(path):
    """A dark scribble on white paper, like a scanned signature (no transparency)."""
    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 100), False)
    pix.clear_with(255)
    for x in range(20, 280):
        y = 50 + int(25 * __import__("math").sin(x / 15))
        for dy in range(-2, 3):
            pix.set_pixel(x, y + dy, (10, 20, 80))
    pix.save(str(path))
    return path


def test_insert_signature_image(engine, tmp_path):
    import pymupdf
    _, doc_id = _open_copy(engine, tmp_path)
    sig = _signature_png(tmp_path / "signature.png")
    # A box 200 x 200 points near the bottom left (viewer coordinates: y goes up).
    r = engine.call("images.insert", doc_id=doc_id, page=1, rect=[60, 100, 260, 300], path=str(sig), clear_white=True)
    res = r["result"]
    assert res["can_undo"] and res["unsaved"]
    x0, y0, x1, y1 = res["pdf_rect"]
    # The picture keeps its 3:1 shape and is centred in the box.
    assert abs((x1 - x0) - 200) < 0.5 and abs((y1 - y0) - 200 / 3) < 0.5
    assert abs((y0 + y1) / 2 - 200) < 0.5
    out = tmp_path / "signed.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    doc = pymupdf.open(out)
    infos = doc[1].get_image_info(xrefs=True)
    assert len(infos) == 1
    smask = doc.xref_get_key(infos[0]["xref"], "SMask")
    assert smask[0] == "xref", "white paper should be see-through"
    mask = pymupdf.Pixmap(doc, int(smask[1].split()[0]))
    solid = sum(1 for v in mask.samples if v == 255)
    clear = sum(1 for v in mask.samples if v == 0)
    assert solid > 500 and clear > 20000, (solid, clear)  # ink stays, paper goes
    # Undo takes it away again.
    assert engine.call("edit.undo", doc_id=doc_id)["result"]["can_undo"] is False


def test_insert_image_refuses_bad_files(engine, tmp_path):
    _, doc_id = _open_copy(engine, tmp_path)
    fake = tmp_path / "notes.txt"
    fake.write_text("hello")
    r = engine.call("images.insert", doc_id=doc_id, page=0, rect=[0, 0, 100, 100], path=str(fake))
    assert r["error"]["code"] == "bad_image"
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not really a png")
    r = engine.call("images.insert", doc_id=doc_id, page=0, rect=[0, 0, 100, 100], path=str(broken))
    assert r["error"]["code"] == "bad_image"
    assert engine.call("edit.state", doc_id=doc_id)["result"]["can_undo"] is False


def test_move_and_resize_picture(engine, tmp_path):
    import pymupdf
    _, doc_id = _open_copy(engine, tmp_path)
    sig = _signature_png(tmp_path / "signature.png")
    prev = engine.call("images.preview", path=str(sig), clear_white=True)["result"]
    assert prev["width"] == 300 and prev["height"] == 100 and prev["png_base64"]
    # Placed with an exact box chosen by the user.
    placed = engine.call("images.insert", doc_id=doc_id, page=0, rect=[100, 100, 250, 150], path=str(sig),
                         clear_white=True, exact=True)["result"]
    assert [round(v) for v in placed["pdf_rect"]] == [100, 100, 250, 150]
    found = engine.call("images.at", doc_id=doc_id, page=0, x=175, y=125)["result"]
    assert found["found"] and [round(v) for v in found["pdf_rect"]] == [100, 100, 250, 150]
    assert engine.call("images.at", doc_id=doc_id, page=0, x=500, y=700)["result"]["found"] is False
    moved = engine.call("images.move", doc_id=doc_id, page=0, x=175, y=125, rect=[300, 400, 500, 480])["result"]
    assert [round(v) for v in moved["pdf_rect"]] == [300, 400, 500, 480]
    out = tmp_path / "moved.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as doc:
        infos = [i for i in doc[0].get_image_info(xrefs=True) if i["bbox"][2] - i["bbox"][0] > 2]
        assert len(infos) == 1
        assert [round(v) for v in infos[0]["bbox"]] == [300, round(842 - 480), 500, round(842 - 400)]
        assert doc.xref_get_key(infos[0]["xref"], "SMask")[0] == "xref"  # still see-through
    # One undo puts it back where it was.
    engine.call("edit.undo", doc_id=doc_id)
    back = engine.call("images.at", doc_id=doc_id, page=0, x=175, y=125)["result"]
    assert back["found"]


def test_add_text_in_nearby_font_and_move_it(engine, tmp_path):
    import pymupdf
    src = tmp_path / "form.pdf"
    src.write_bytes((CORPUS / "financial-report.pdf").read_bytes())
    doc_id = engine.call("document.open", path=str(src))["result"]["doc_id"]
    style = engine.call("text.style_at", doc_id=doc_id, page=0, x=60, y=842 - 470)["result"]
    assert style["font"] and style["size"] > 3
    r = engine.call("text.add", doc_id=doc_id, page=0, x=300, y=100, text="Signed: J Smith\n9 December 2026",
                    size=10)["result"]
    assert r["status"] == "ok" and r["can_undo"]
    x0, y0, x1, y1 = r["pdf_rect"]
    assert abs(x0 - 300) < 0.5 and abs(y1 - 100) < 0.5 and y1 - y0 > 20
    block = engine.call("text.block_at", doc_id=doc_id, page=0, x=310, y=95)["result"]
    assert block["found"] and "Signed: J Smith" in block["text"]
    moved = engine.call("text.move", doc_id=doc_id, page=0, x=310, y=95, dx=-200, dy=50)["result"]
    assert moved["status"] == "ok", moved
    out = tmp_path / "added.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as doc:
        page = doc[0]
        hit = page.search_for("Signed: J Smith")
        assert len(hit) == 1
        assert abs(hit[0].x0 - 100) < 1  # moved left by 200
        assert abs(hit[0].y0 - (842 - 150)) < 4  # and up by 50
        assert "9 December 2026" in page.get_text()


def test_add_text_bold_uses_the_documents_own_bold_font(engine, tmp_path):
    import pymupdf
    src = tmp_path / "form.pdf"
    src.write_bytes((CORPUS / "financial-report.pdf").read_bytes())
    doc_id = engine.call("document.open", path=str(src))["result"]["doc_id"]
    r = engine.call("text.add", doc_id=doc_id, page=0, x=60, y=150, text="Bold note", size=10, bold=True)["result"]
    assert r["status"] == "ok"
    out = tmp_path / "bold.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as doc:
        spans = [s for b in doc[0].get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]
                 if s["text"] == "Bold note"]
        assert spans and "bold" in spans[0]["font"].lower()


def test_scans_can_be_added_to(engine, tmp_path):
    import pymupdf
    src = tmp_path / "scan.pdf"
    src.write_bytes((CORPUS / "scanned.pdf").read_bytes())
    doc_id = engine.call("document.open", path=str(src))["result"]["doc_id"]
    style = engine.call("text.style_at", doc_id=doc_id, page=0, x=100, y=700)["result"]
    assert style["font"] == "Helvetica" and style["size"] == 11
    r = engine.call("text.add", doc_id=doc_id, page=0, x=100, y=700, text="Received 9/12/2026", size=12)["result"]
    assert r["status"] == "ok"
    # The scanned page picture itself is never picked up to be moved.
    assert engine.call("images.at", doc_id=doc_id, page=0, x=300, y=400)["result"]["found"] is False
    assert engine.call("text.block_at", doc_id=doc_id, page=0, x=105, y=692)["result"]["found"] is True
    out = tmp_path / "scan-added.pdf"
    engine.call("document.save", doc_id=doc_id, path=str(out))
    with pymupdf.open(out) as doc:
        assert "Received 9/12/2026" in doc[0].get_text()
        assert len(doc[0].get_image_info()) == 1


def _photo(path, w=3000, h=2000):
    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
    pix.clear_with(180)
    pix.save(str(path), jpg_quality=85)
    return path


def test_open_a_picture_as_pdf(engine, tmp_path):
    import pymupdf
    photo = _photo(tmp_path / "receipt.jpg")
    before = photo.read_bytes()
    info = engine.call("document.open", path=str(photo))["result"]
    assert info["from_pictures"] and info["name"] == "receipt.pdf" and info["page_count"] == 1
    state = engine.call("edit.state", doc_id=info["doc_id"])["result"]
    assert state["unsaved"] is True
    out = tmp_path / "receipt.pdf"
    engine.call("document.save", doc_id=info["doc_id"], path=str(out))
    assert photo.read_bytes() == before  # the picture itself is never touched
    with pymupdf.open(out) as doc:
        page = doc[0]
        assert round(page.rect.width) == 842 and round(page.rect.height) == 595  # landscape A4 for a wide photo
        # The JPEG is kept as JPEG, not re-compressed.
        xref = [x for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "Subtype")[1] == "/Image"][0]
        assert doc.xref_get_key(xref, "Filter")[1] == "/DCTDecode"


def test_combine_pictures_into_one_pdf(engine, tmp_path):
    a = _photo(tmp_path / "a.jpg", 1000, 1500)
    b = _photo(tmp_path / "b.jpg", 1500, 1000)
    info = engine.call("document.from_pictures", paths=[str(a), str(b)], name="Scans.pdf")["result"]
    assert info["page_count"] == 2 and info["name"] == "Scans.pdf"
    bad = tmp_path / "photo.heic"
    bad.write_bytes(b"not readable")
    r = engine.call("document.from_pictures", paths=[str(a), str(bad)])
    assert r["error"]["code"] == "bad_image" and "HEIC" in r["error"]["message"]
