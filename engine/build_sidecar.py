"""Build the engine into a folder that the installer ships beside the app.

Output: app/src-tauri/engine-dist/  (engine[.exe] plus its libraries).
A folder starts much faster than a single-file build, which would unpack
itself on every start (and the engine starts again for each conversion).
Run from the repo root:  python engine/build_sidecar.py
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
OUT = ROOT / "app" / "src-tauri" / "engine-dist"


def main() -> int:
    build = ENGINE / "build"
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
         "--name", "engine", "--paths", str(ENGINE),
         "--distpath", str(build / "dist"), "--workpath", str(build / "work"),
         "--specpath", str(build), str(ENGINE / "footes_engine" / "__main__.py")],
        check=True,
    )
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(build / "dist" / "engine", OUT)
    exe = ".exe" if sys.platform == "win32" else ""
    print(f"Engine built: {OUT / ('engine' + exe)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
