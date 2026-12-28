"""xess-xmx-linux: the pinned release, where the plugin keeps it, and what an installed copy holds."""

import glob
import os
import re
from typing import Dict, List, Optional

# The one release the plugin installs: the archive's digest is the one GitHub lists for the asset and the one of
# a download (both checked 2026-12-28). Its tools/get-igc.sh, tools/get-xess.sh and tools/get-ffx.sh pin their own
# downloads (Intel's IGC and ocloc packages, the XeSS SDK, AMD's FidelityFX loader) by sha256; they are the same
# files as in 20261219. stable: the archive's Mesa build without the XMX patches (lib/mesa-stock-26.3.3/), the one
# that goes with the layer; its other two builds (lib/mesa-26.3.3/, lib/mesa-26.1.2/) are patched.
PACKAGE = {
    "name": "xess-xmx-linux",
    "version": "20261226",
    "url": "https://github.com/HHHHanasak1/xess-xmx-linux/releases/download/20261226/xess-xmx-linux-20261226.zip",
    "sha256": "3bf1542ae4f271536f8a7ff3cc0c4b118d7c4bef3ca228fd0f1cb65c61f58ed0",
    "size": 25856941,
    "top": "xess-xmx-linux-20261226",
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
    """parts: the missing files of the compiler and the XeSS SDK (fetched_missing, the same sets as the Installed
    tab's), so that the XMX check and Installed never disagree."""
    if not pkg_dir:
        return {"dir": None, "present": False, "ready": False, "missing": list(REQUIRED), "compiler": False,
                "xess_sdk": None, "version": None, "parts": {p: list(FETCHED[p]) for p in ("igc", "sdk")}}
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
            "missing": missing, "compiler": compiler, "xess_sdk": sdk, "version": m.group(1) if m else None,
            "parts": {p: fetched_missing(pkg_dir, p) for p in ("igc", "sdk")}}


# The parts the package's own scripts fetch into it (tools/get-igc.sh, get-xess.sh, get-ffx.sh, 20261226): the files
# each needs, relative to the package; a glob pattern where the scripts name a file by version.
FETCHED = {
    "igc": ("igc/neo/bin/ocloc*", "igc/igc/**/libigc.so*"),
    "sdk": ("xess/VERSION", "xess/libxess.dll", "xess/libxess_dx11.dll", "xess/libxess_fg.dll", "xess/libxell.dll"),
    "ffx": ("ffx/amd_fidelityfx_loader_dx12.dll", "ffx/amd_fidelityfx_upscaler_dx12.dll",
            "ffx/amd_fidelityfx_framegeneration_dx12.dll"),
}
FETCHED_DIRS = {"igc": "igc", "sdk": "xess", "ffx": "ffx"}
BRIDGE_DIR = "dx11bridge"


def fetched_missing(pkg_dir: str, part: str) -> List[str]:
    """The files of one fetched part that are not there (ocloc must be executable)."""
    missing = []
    for rel in FETCHED[part]:
        pattern = os.path.join(pkg_dir, rel)
        if "*" not in rel:
            ok = os.path.isfile(pattern)
        else:
            found = [p for p in glob.glob(pattern, recursive=True) if os.path.isfile(p)]
            ok = any(os.access(p, os.X_OK) for p in found) if "ocloc" in rel else bool(found)
        if not ok:
            missing.append(rel.replace("**/", "").replace("*", ""))
    return missing


def _release(pkg_dir: str) -> str:
    m = re.search(r"xess-xmx-linux-(\d+)$", os.path.basename(os.path.normpath(pkg_dir)))
    return m.group(1) if m else ""


def installed(paths: Paths) -> List[str]:
    """The plugin's own unpacked releases, oldest first (an older one stays until nothing uses it any more)."""
    found = [os.path.dirname(p) for p in glob.glob(os.path.join(paths.pkg_root, "xess-xmx-linux-*", "xmx-stock.sh"))]
    return sorted((d for d in found if _release(d)), key=_release)


def installed_dir(paths: Paths, spec: Dict = PACKAGE) -> str:
    """The plugin's package in use: the pinned release once it is unpacked, else the newest older one (which keeps
    working until the panel updates it), else where the pinned one goes."""
    pinned = paths.pkg_dir(spec)
    if os.path.isfile(os.path.join(pinned, "xmx-stock.sh")):
        return pinned
    found = installed(paths)
    return found[-1] if found else pinned


def find_packages(home: str) -> List[str]:
    """Copies of xess-xmx-linux unpacked by hand in the home folder (not the plugin's)."""
    return sorted(os.path.dirname(p) for p in glob.glob(os.path.join(home, "xess-xmx-linux-*", "xmx-stock.sh")))
