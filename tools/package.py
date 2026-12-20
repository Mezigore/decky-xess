#!/usr/bin/env python3
"""Builds out/decky-xess.zip in the layout Decky Loader installs from a file or URL:
decky-xess/{dist/index.js, main.py, plugin.json, package.json, LICENSE, README.md, py_modules/, bin/}.
Run `pnpm build` first. Nothing third-party goes in: the plugin downloads xess-xmx-linux itself."""

import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "decky-xess"
FILES = ["dist/index.js", "main.py", "plugin.json", "package.json", "LICENSE", "README.md"]
TREES = ["py_modules", "bin"]


def add(z: zipfile.ZipFile, rel: str) -> None:
    src = os.path.join(ROOT, rel)
    info = zipfile.ZipInfo(NAME + "/" + rel.replace(os.sep, "/"), date_time=(2026, 1, 1, 0, 0, 0))
    mode = 0o755 if os.access(src, os.X_OK) else 0o644
    info.external_attr = (0o100000 | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    with open(src, "rb") as f:
        z.writestr(info, f.read())


def main() -> int:
    missing = [f for f in FILES if not os.path.isfile(os.path.join(ROOT, f))]
    if missing:
        print("missing: %s (run pnpm build first)" % ", ".join(missing), file=sys.stderr)
        return 1
    out = os.path.join(ROOT, "out", NAME + ".zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        for f in FILES:
            add(z, f)
        for t in TREES:
            for dirpath, dirs, files in os.walk(os.path.join(ROOT, t)):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                for fn in sorted(files):
                    if fn.endswith(".pyc"):
                        continue
                    add(z, os.path.relpath(os.path.join(dirpath, fn), ROOT))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
