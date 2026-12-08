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
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "footes_engine"], cwd=ROOT / "engine",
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
def engine():
    e = Engine()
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
