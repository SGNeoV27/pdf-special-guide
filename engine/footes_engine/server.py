"""JSON-lines request loop.

Request:  {"id": 7, "method": "document.info", "params": {"path": "..."}}
Reply:    {"id": 7, "result": {...}}
     or   {"id": 7, "error": {"code": "not_found", "message": "..."}}

On start the engine writes {"event": "ready", "version": "..."} so the app
knows it is up. Only replies and events go to stdout; logs go to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

from footes_engine import __version__, jobs, recent
from footes_engine.methods import METHODS, EngineError


def handle(line: str) -> dict | None:
    try:
        request = json.loads(line)
    except json.JSONDecodeError:
        return {"id": None, "error": {"code": "bad_json", "message": "Request was not valid JSON."}}
    if not isinstance(request, dict):
        return {"id": None, "error": {"code": "bad_request", "message": "Request must be an object."}}
    req_id = request.get("id")
    if request.get("method") == "shutdown":
        return {"id": req_id, "result": {"stopping": True}}
    method = METHODS.get(request.get("method"))
    if method is None:
        return {"id": req_id, "error": {"code": "unknown_method",
                                        "message": f"Unknown request: {request.get('method')}"}}
    params = request.get("params") or {}
    try:
        return {"id": req_id, "result": method(params)}
    except EngineError as exc:
        return {"id": req_id, "error": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # never let one bad request stop the engine
        traceback.print_exc(file=sys.stderr)
        return {"id": req_id, "error": {"code": "internal", "message": f"Unexpected engine error: {exc}"}}


def _clear_view_copies() -> None:
    """Remove viewer copies left behind if the app was closed suddenly."""
    folder = os.path.join(recent.data_dir(), "view")
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--worker"]:
        # The same program, started again to run one long job.
        if argv[1:2] == ["convert"]:
            from footes_engine.convert import run_worker

            return run_worker(argv[2:])
        sys.stderr.write(f"Unknown worker: {argv[1:2]}\n")
        return 2
    parser = argparse.ArgumentParser(prog="engine")
    parser.add_argument("--data-dir", help="Folder for the engine's own files (recent list)")
    args = parser.parse_args(argv)
    if args.data_dir:
        recent.set_data_dir(args.data_dir)
    _clear_view_copies()
    # Paths and text can contain any character; never depend on the console code page.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    _send({"event": "ready", "version": __version__})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        reply = handle(line)
        if reply is not None:
            _send(reply)
            if (reply.get("result") or {}).get("stopping"):
                break
    jobs.cancel_all()
    return 0
