"""Long jobs (conversion now; OCR and batches later), each in its own process.

The request loop never waits for a job: it starts one and the interface asks
for its progress. A job can be cancelled, and a job that crashes only fails itself.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time


def worker_command(*args: str) -> list[str]:
    """How to start this engine again as a worker, packaged or not."""
    if getattr(sys, "frozen", False):  # PyInstaller build: the engine is one program
        return [sys.executable, "--worker", *args]
    return [sys.executable, "-m", "footes_engine", "--worker", *args]


class Job:
    def __init__(self, job_id: str, kind: str, args: list[str], stdin_text: str, cleanup=None):
        self.id = job_id
        self.kind = kind
        self.state = "running"   # running | done | failed | cancelled
        self.progress = 0.0
        self.message = "Starting"
        self.result: dict = {}
        self.error: str | None = None
        self.started = time.time()
        self._cleanup = cleanup
        extra = {}
        if sys.platform == "win32":
            extra["creationflags"] = 0x08000000  # CREATE_NO_WINDOW: no console flash
        else:
            extra["start_new_session"] = True     # own process group, so cancel stops all of it
        self.proc = subprocess.Popen(
            worker_command(kind, *args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", **extra)
        self.proc.stdin.write(stdin_text + "\n")
        self.proc.stdin.close()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "progress" in msg:
                self.progress = float(msg["progress"])
                self.message = msg.get("message", self.message)
            if msg.get("done"):
                self.result = {k: v for k, v in msg.items() if k != "done"}
                self.message = "Finishing"
            if msg.get("error"):
                self.error = msg["error"]
        self.proc.wait()
        # Tidy up before reporting the job as over, so nothing is left behind once it says so.
        if self._cleanup:
            self._cleanup()
        if self.state == "running":
            if self.result and not self.error:
                self.progress, self.message, self.state = 1.0, "Finished", "done"
            else:
                self.state = "failed"
                self.error = self.error or f"The job stopped unexpectedly (code {self.proc.returncode})."

    def cancel(self):
        if self.state == "running":
            self.state = "cancelled"
            self.message = "Cancelled"
            _kill_tree(self.proc)

    def status(self) -> dict:
        return {"job_id": self.id, "kind": self.kind, "state": self.state, "progress": self.progress,
                "message": self.message, "result": self.result, "error": self.error,
                "seconds": round(time.time() - self.started, 1)}


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop a worker and anything it started. A packaged engine runs as two
    processes (a small launcher and Python itself), so killing one is not enough."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=0x08000000)
    else:
        import os
        import signal

        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()


_jobs: dict[str, Job] = {}
_next = 0


def start(kind: str, args: list[str], stdin_text: str = "", cleanup=None) -> Job:
    global _next
    _next += 1
    job = Job(f"job{_next}", kind, args, stdin_text, cleanup)
    _jobs[job.id] = job
    return job


def get(job_id: str) -> Job | None:
    return _jobs.get(job_id)


def cancel_all() -> None:
    for job in _jobs.values():
        job.cancel()
