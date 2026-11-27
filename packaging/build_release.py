"""Build the package and put everything a club member needs into one zip.

Run from the project folder:  python packaging/build_release.py
Result: dist/myclub-mcp-<version>.zip and the same file as dist/myclub-mcp.zip  (wheel + installers + instructions)
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"


def main() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    shutil.rmtree(DIST, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(DIST), str(ROOT)], check=True)
    (wheel,) = DIST.glob("myclub_mcp-*.whl")

    target = DIST / f"myclub-mcp-{version}.zip"
    folder = f"myclub-mcp-{version}"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(wheel, f"{folder}/{wheel.name}")
        # Line endings matter to the shells that run these: CRLF for cmd, LF for sh.
        for name, newline in (("install.cmd", "\r\n"), ("install.sh", "\n")):
            text = (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")
            bundle.writestr(f"{folder}/{name}", text.replace("\n", newline).encode("utf-8"))
        for name in ("README.md", "LUEMINUT.md"):
            bundle.write(ROOT / name, f"{folder}/{name}")
    # The same zip under a name without the version, so that one link always fetches the newest:
    # https://github.com/<owner>/<repo>/releases/latest/download/myclub-mcp.zip
    shutil.copyfile(target, DIST / "myclub-mcp.zip")
    print(f"built {target.relative_to(ROOT)} ({target.stat().st_size // 1024} kB): "
          + ", ".join(sorted(info.filename.split('/', 1)[1] for info in zipfile.ZipFile(target).infolist())))


if __name__ == "__main__":
    main()
