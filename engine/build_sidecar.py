"""Build the engine into one executable that Tauri ships beside the app.

Tauri looks for app/src-tauri/binaries/engine-<target triple>[.exe].
Run from the repo root:  python engine/build_sidecar.py
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
OUT = ROOT / "app" / "src-tauri" / "binaries"


def target_triple() -> str:
    out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("Could not read the Rust host target from rustc -vV")


def main() -> int:
    build = ENGINE / "build"
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
         "--name", "engine", "--paths", str(ENGINE),
         "--distpath", str(build / "dist"), "--workpath", str(build / "work"),
         "--specpath", str(build), str(ENGINE / "footes_engine" / "__main__.py")],
        check=True,
    )
    exe = ".exe" if sys.platform == "win32" else ""
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"engine-{target_triple()}{exe}"
    shutil.copy2(build / "dist" / f"engine{exe}", dest)
    print(f"Engine built: {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
