"""Check a packaged engine really works: open a PDF and convert it to Word.

Usage: python engine/smoke_packaged.py <path to packaged engine program>
Run by the Windows build after PyInstaller, so a missing library is caught there.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main() -> int:
    exe = sys.argv[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        proc = subprocess.Popen([exe, "--data-dir", tmp], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True, encoding="utf-8")
        print(proc.stdout.readline().strip())
        n = 0

        def call(method, **params):
            nonlocal n
            n += 1
            proc.stdin.write(json.dumps({"id": n, "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline())
            if "error" in reply:
                raise SystemExit(f"{method} failed: {reply['error']}")
            return reply["result"]

        print("converters:", call("convert.options")["methods"])
        pdf = ROOT / "poc" / "corpus" / "public" / "financial-report.pdf"
        doc = call("document.open", path=str(pdf))["doc_id"]
        out = pathlib.Path(tmp, "out.docx")
        job = call("convert.start", doc_id=doc, path=str(out))["job_id"]
        start = time.time()
        while True:
            st = call("job.status", job_id=job)
            if st["state"] != "running":
                break
            if time.time() - start > 300:
                raise SystemExit("conversion timed out")
            time.sleep(0.5)
        call("shutdown")
        proc.wait(timeout=30)  # let it close its files before the folder is removed
        print("conversion:", st["state"], st.get("error") or "", f"{st['seconds']}s")
        if st["state"] != "done" or out.stat().st_size < 1000:
            return 1
    print("PACKAGED ENGINE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
