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
