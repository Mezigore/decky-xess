"""xess-xmx-linux: the pinned release, where the plugin keeps it, and what an installed copy holds."""

import glob
import os
import re
from typing import Dict, List, Optional

# The one release the plugin installs: the archive's digest is the one GitHub lists for the asset (checked
# 2026-12-20). Its tools/get-igc.sh and tools/get-xess.sh pin their own downloads (Intel's IGC and ocloc
# packages, the XeSS SDK) by sha256. stable: the package's Mesa build without the XMX patches that goes with the
# layer, from release 20261226 on (lib/mesa-stock-26.3.3/); this release has none of that name.
PACKAGE = {
    "name": "xess-xmx-linux",
    "version": "20261219",
    "url": "https://github.com/HHHHanasak1/xess-xmx-linux/releases/download/20261219/xess-xmx-linux-20261219.zip",
    "sha256": "e450271fddb1181424d4a488d2e698586378e2d2373878818944bda06a8439de",
    "size": 33885355,
    "top": "xess-xmx-linux-20261219",
    "stable": "stock-26.3.3",
}

REQUIRED = (
    "xmx-stock.sh",
    "layer/libVkLayer_xess_xmx.so",
    "layer/VkLayer_xess_xmx.json",
    "layer/gpu-ids.txt",
    "igdext64.dll",
    "ControlLib.dll",
    "tools/proton-hook.py",
    "tools/cm-compile.sh",
)
SHIM_MARK = b"IGDEXT_"         # in the package's igdext64.dll (tools/steam-libraries.sh: xmx_is_shim)
CONTROLLIB_MARK = b"XESS_FG"   # in the package's ControlLib.dll (xmx_is_controllib)
HOOK_MARK = "xess-xmx proton hook"
FAUX_MARK = ".made-by-xess-xmx"


class Paths:
    """Everything the plugin writes outside Steam's folders lives under one folder, by default
    ~/.local/share/decky-xess: bin/ (the launch wrapper), games/ (settings per game), runs/ (what the wrapper
    started), pkg/ (the package), downloads/, installed.json (every file changed in Steam's folders)."""

    def __init__(self, home: str, base: Optional[str] = None, cache: Optional[str] = None):
        self.home = home
        self.base = base or os.path.join(home, ".local", "share", "decky-xess")
        self.bin = os.path.join(self.base, "bin")
        self.wrapper = os.path.join(self.bin, "decky-xess-run")
        self.games = os.path.join(self.base, "games")
        self.runs = os.path.join(self.base, "runs")
        self.pkg_root = os.path.join(self.base, "pkg")
        self.downloads = os.path.join(self.base, "downloads")
        self.manifest = os.path.join(self.base, "installed.json")
        self.settings = os.path.join(self.base, "settings.json")
        self.cache = cache or os.path.join(home, ".cache", "xess-xmx")

    def pkg_dir(self, spec: Dict = PACKAGE) -> str:
        return os.path.join(self.pkg_root, spec["top"])


def read_gpu_ids(path: str) -> Optional[Dict[int, str]]:
    """layer/gpu-ids.txt: "<generation> <PCI device id>" per line, # comments."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    out: Dict[int, str] = {}
    for line in lines:
        line = line.split("#", 1)[0].strip()
        parts = line.split()
        if len(parts) == 2:
            try:
                out[int(parts[1], 16)] = parts[0]
            except ValueError:
                continue
    return out


def state(pkg_dir: Optional[str]) -> Dict:
    if not pkg_dir:
        return {"dir": None, "present": False, "ready": False, "missing": list(REQUIRED), "compiler": False,
                "xess_sdk": None, "version": None}
    present = os.path.isfile(os.path.join(pkg_dir, "xmx-stock.sh"))
    missing = [r for r in REQUIRED if not os.path.isfile(os.path.join(pkg_dir, r))]
    compiler = any(os.access(p, os.X_OK) for p in glob.glob(os.path.join(pkg_dir, "igc", "neo", "bin", "ocloc*")))
    sdk = None
    try:
        with open(os.path.join(pkg_dir, "xess", "VERSION")) as f:
            sdk = f.read().strip() or None
    except OSError:
        pass
    m = re.search(r"xess-xmx-linux-(\d+)", os.path.basename(os.path.normpath(pkg_dir)))
    return {"dir": pkg_dir, "present": present, "ready": present and not missing and compiler and bool(sdk),
            "missing": missing, "compiler": compiler, "xess_sdk": sdk, "version": m.group(1) if m else None}


def find_packages(home: str) -> List[str]:
    """Copies of xess-xmx-linux unpacked by hand in the home folder (not the plugin's)."""
    return sorted(os.path.dirname(p) for p in glob.glob(os.path.join(home, "xess-xmx-linux-*", "xmx-stock.sh")))
