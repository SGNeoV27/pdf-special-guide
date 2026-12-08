"""User settings, kept as a small JSON file in the app's data folder."""

from __future__ import annotations

import json
import os
import tempfile

from footes_engine import recent

DEFAULTS = {
    "theme": "system",          # system | light | dark
    "check_for_updates": True,  # decided in the brief (D6): on by default, user can turn off
}
ALLOWED = {
    "theme": {"system", "light", "dark"},
    "check_for_updates": {True, False},
}


def _path() -> str:
    return os.path.join(recent.data_dir(), "settings.json")


def load() -> dict:
    values = dict(DEFAULTS)
    try:
        with open(_path(), encoding="utf-8") as fh:
            stored = json.load(fh)
        for key, value in stored.items():
            if key in ALLOWED and value in ALLOWED[key]:
                values[key] = value
    except (OSError, ValueError):
        pass  # missing or damaged file: use the defaults
    return values


def update(changes: dict) -> dict:
    values = load()
    for key, value in changes.items():
        if key not in ALLOWED:
            raise ValueError(f"Unknown setting: {key}")
        if value not in ALLOWED[key]:
            raise ValueError(f"Not a valid value for {key}: {value!r}")
        values[key] = value
    folder = recent.data_dir()
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(values, fh, indent=2)
    os.replace(tmp, _path())
    return values
