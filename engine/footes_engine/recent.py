"""Recent files, kept in a small SQLite database in the app's data folder."""

from __future__ import annotations

import os
import sqlite3
import time

_db: sqlite3.Connection | None = None
_data_dir: str | None = None


def set_data_dir(path: str) -> None:
    """Called once at start with the app's own data folder."""
    global _data_dir, _db
    _data_dir = path
    if _db is not None:
        _db.close()
        _db = None


def data_dir() -> str:
    """The engine's own folder: the app's data folder, or one in the user's home."""
    folder = _data_dir or os.path.join(os.path.expanduser("~"), ".footes-pdf-editor")
    os.makedirs(folder, exist_ok=True)
    return folder


def _conn() -> sqlite3.Connection:
    global _db
    if _db is None:
        folder = data_dir()
        _db = sqlite3.connect(os.path.join(folder, "recent.sqlite3"))
        _db.execute(
            "CREATE TABLE IF NOT EXISTS recent ("
            " key TEXT PRIMARY KEY, path TEXT NOT NULL, name TEXT NOT NULL,"
            " page_count INTEGER, opened_at REAL NOT NULL)"
        )
        _db.commit()
    return _db


def _key(path: str) -> str:
    # Windows paths are not case-sensitive, so C:\A.pdf and c:\a.pdf are one file.
    return os.path.normcase(os.path.abspath(path))


def add(path: str, name: str, page_count: int | None) -> None:
    db = _conn()
    db.execute(
        "INSERT INTO recent (key, path, name, page_count, opened_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(key) DO UPDATE SET path=excluded.path, name=excluded.name,"
        " page_count=excluded.page_count, opened_at=excluded.opened_at",
        (_key(path), path, name, page_count, time.time()),
    )
    # Keep the list short.
    db.execute("DELETE FROM recent WHERE key NOT IN (SELECT key FROM recent ORDER BY opened_at DESC LIMIT 50)")
    db.commit()


def list_files(limit: int = 15) -> list[dict]:
    rows = _conn().execute(
        "SELECT path, name, page_count, opened_at FROM recent ORDER BY opened_at DESC LIMIT ?", (limit,)
    ).fetchall()
    return [
        {"path": p, "name": n, "page_count": c, "opened_at": t, "exists": os.path.isfile(p)}
        for p, n, c, t in rows
    ]


def remove(path: str) -> None:
    db = _conn()
    db.execute("DELETE FROM recent WHERE key = ?", (_key(path),))
    db.commit()


def clear() -> None:
    db = _conn()
    db.execute("DELETE FROM recent")
    db.commit()
