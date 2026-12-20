"""Where xess-xmx-linux's files go in a Proton and a prefix, and what is there now (read only).

The places follow the package's install.sh (shim_pass): the shim igdext64.dll replaces the one a Proton bundles
(the original kept as igdext64.dll.stock) and goes into each driver store folder igd_faux.inf_1 of the prefix
(any spelling of driverstore/filerepository: Wine takes a name as it exists); ControlLib.dll goes into the
prefix's system32; user_settings.py next to the Proton's proton script runs the package's tools/proton-hook.py."""

import os
import re
from typing import Dict, List, Optional

from .package import CONTROLLIB_MARK, HOOK_MARK, SHIM_MARK
from .sysutil import file_contains

PROTON_IGDEXT = os.path.join("files", "lib", "wine", "igdext", "x86_64-windows", "igdext64.dll")


def _ci_children(parent: str, name: str) -> List[str]:
    try:
        return [os.path.join(parent, e) for e in sorted(os.listdir(parent)) if e.lower() == name.lower()]
    except OSError:
        return []


def system32(compatdata: str) -> str:
    return os.path.join(compatdata, "pfx", "drive_c", "windows", "system32")


def filerepositories(compatdata: str) -> List[str]:
    out = []
    for ds in _ci_children(system32(compatdata), "driverstore"):
        out.extend(p for p in _ci_children(ds, "filerepository") if os.path.isdir(p))
    return out


def faux_dirs(compatdata: str) -> List[str]:
    out = []
    for r in filerepositories(compatdata):
        out.extend(p for p in _ci_children(r, "igd_faux.inf_1") if os.path.isdir(p))
    return out


def is_shim(path: str) -> bool:
    return os.path.isfile(path) and file_contains(path, SHIM_MARK)


def hook_package(user_settings: str) -> Optional[str]:
    """The package folder whose tools/proton-hook.py an xess-xmx hook runs."""
    try:
        with open(user_settings, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    if HOOK_MARK not in text:
        return None
    m = re.search(r"[\"']([^\"']+)/tools/proton-hook\.py[\"']", text)
    return m.group(1) if m else ""


def proton_state(proton_dir: str, pkg_dir: Optional[str] = None) -> Dict:
    f = os.path.join(proton_dir, PROTON_IGDEXT)
    if not os.path.isfile(f):
        igdext = "none"
    else:
        igdext = "shim" if is_shim(f) else "stock"
    u = os.path.join(proton_dir, "user_settings.py")
    if not os.path.isfile(u):
        hook = "none"
        hook_pkg = None
    else:
        hook_pkg = hook_package(u)
        if hook_pkg is None:
            hook = "user"
        elif pkg_dir and os.path.realpath(hook_pkg) == os.path.realpath(pkg_dir):
            hook = "ours"
        else:
            hook = "other"
    return {"dir": proton_dir, "name": os.path.basename(proton_dir), "igdext": igdext,
            "stock_backup": os.path.isfile(f + ".stock"), "hook": hook, "hook_package": hook_pkg}


def prefix_state(compatdata: str) -> Dict:
    repos = filerepositories(compatdata)
    faux = faux_dirs(compatdata)
    shims = [os.path.join(d, "igdext64.dll") for d in faux]
    cl = os.path.join(system32(compatdata), "ControlLib.dll")
    if not os.path.isfile(cl):
        controllib = "none"
    else:
        controllib = "package" if file_contains(cl, CONTROLLIB_MARK) else "other"
    return {"dir": compatdata, "ready": bool(repos), "faux_dirs": faux,
            "shim": bool(shims) and all(is_shim(s) for s in shims), "controllib": controllib}


DXVK_DXGI = os.path.join("files", "lib", "wine", "dxvk", "x86_64-windows", "dxgi.dll")


def dxvk_hides_intel(proton_dir: str) -> bool:
    """True for a Proton whose DXVK reports the Intel GPU as an AMD one whenever a libxess module is loaded, whatever
    its version (DXVK before its XeSS version check, e.g. Proton 11.0's v2.7.1-504-g4ea31ab2: "Detected XeSS usage,
    hiding Intel GPU Vendor"): XeSS then takes DP4a. Newer DXVK checks the version ("XeSS version info") and keeps
    the Intel GPU for XeSS 2.0.2.68 and newer."""
    f = os.path.join(proton_dir, DXVK_DXGI)
    return file_contains(f, b"Detected XeSS usage") and not file_contains(f, b"XeSS version info")
