"""What a game's folder holds: its upscaler libraries (with versions) and anti-cheat."""

import os
from collections import deque
from typing import Dict, List, Optional

from . import pe

# file name (lower case) -> (family, what it is)
UPSCALER_DLLS = {
    "libxess.dll": ("xess", "XeSS super resolution"),
    "libxess_dx11.dll": ("xess", "XeSS super resolution, DX11"),
    "libxess_fg.dll": ("xess", "XeSS frame generation"),
    "libxell.dll": ("xess", "XeSS low latency"),
    "nvngx_dlss.dll": ("dlss", "DLSS super resolution"),
    "nvngx_dlssg.dll": ("dlss", "DLSS frame generation"),
    "nvngx_dlssd.dll": ("dlss", "DLSS ray reconstruction"),
    "amd_fidelityfx_dx12.dll": ("fsr", "FSR 3.1, DX12"),
    "amd_fidelityfx_vk.dll": ("fsr", "FSR 3.1, Vulkan"),
    "amd_fidelityfx_loader_dx12.dll": ("fsr", "FidelityFX loader, DX12"),
    "amd_fidelityfx_upscaler_dx12.dll": ("fsr", "FSR upscaler, DX12"),
    "amd_fidelityfx_framegeneration_dx12.dll": ("fsr", "FSR frame generation, DX12"),
    "ffx_fsr2_api_x64.dll": ("fsr", "FSR 2"),
    "ffx_fsr2_api_dx12_x64.dll": ("fsr", "FSR 2, DX12"),
    "ffx_fsr2_api_vk_x64.dll": ("fsr", "FSR 2, Vulkan"),
    "ffx_fsr3upscaler_x64.dll": ("fsr", "FSR 3 upscaler"),
}

# Super-resolution inputs only. The loader, frame generation and ray reconstruction are not upscalers.
FSR_INPUTS = {"amd_fidelityfx_dx12.dll", "amd_fidelityfx_vk.dll", "amd_fidelityfx_upscaler_dx12.dll",
              "ffx_fsr2_api_x64.dll", "ffx_fsr2_api_dx12_x64.dll", "ffx_fsr2_api_vk_x64.dll",
              "ffx_fsr3upscaler_x64.dll"}
NATIVE = {"libxess.dll", "libxess_dx11.dll"}

# signs of an anti-cheat in the game folder: folder names and file names, lower case
ANTICHEAT = [
    ("EasyAntiCheat", {"easyanticheat", "easyanticheat_eos"},
     {"easyanticheat_x64.dll", "easyanticheat_x64.so", "easyanticheat_eos_setup.exe", "easyanticheat_setup.exe",
      "start_protected_game.exe"}),
    ("BattlEye", {"battleye"}, {"beclient_x64.dll", "beclient.dll", "beservice.exe", "beservice_x64.exe"}),
    ("EA Javelin", {"eaanticheat"}, {"eaanticheat.gameservicelauncher.exe", "eaanticheat.installer.exe"}),
    ("nProtect GameGuard", {"gameguard"}, {"gameguard.des"}),
    ("XIGNCODE3", {"xigncode", "xigncode3"}, {"x3.xem"}),
    ("PunkBuster", set(), {"pbsvc.exe", "pnkbstra.exe", "pnkbstrb.exe"}),
    ("Riot Vanguard", set(), {"vgc.exe", "vgk.sys"}),
    ("mhyprot", set(), {"mhyprot2.sys", "mhyprot3.sys"}),
]

OPTISCALER_MARKERS = {"optiscaler.ini"}

# Leave room for game updates: God of War alone had 156,635 entries on the Atlas (2026-12-23).
MAX_DEPTH = 16
MAX_ENTRIES = 1_000_000
MARKS = tuple(sorted((n, name) for name, dirs, files in ANTICHEAT for n in dirs | files))


def native_xess(root: str) -> Optional[bool]:
    """Cold notice with no panel scan: look in shallow folders first and stop at the first XeSS DLL.
    Never use this shortcut to clear anti-cheat. An incomplete negative isn't worth caching."""
    pending = deque([(root, 0)])
    seen = 0
    complete = True
    while pending:
        folder, depth = pending.popleft()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_ENTRIES:
                        return None
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH:
                            pending.append((entry.path, depth + 1))
                        else:
                            complete = False
                    elif entry.name.lower() in NATIVE and entry.is_file():
                        return True
        except OSError:
            complete = False
    return False if complete else None


def anticheat(root, visit=None):
    """Also embedded in Proton's hook. The panel collects libraries on the same walk."""
    import os
    names = dict(MARKS)
    found = {}
    stack = [("", 0)]
    seen = 0
    while stack:
        rel, depth = stack.pop()
        try:
            with os.scandir(os.path.join(root, rel) if rel else root) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_ENTRIES:
                        found["scan incomplete"] = rel or "."
                        return found
                    name = names.get(entry.name.lower())
                    if name:
                        found.setdefault(name, os.path.join(rel, entry.name))
                    if entry.is_dir():
                        path = os.path.join(rel, entry.name)
                        if depth >= MAX_DEPTH or entry.is_symlink():
                            found.setdefault("scan incomplete", path)
                        else:
                            stack.append((path, depth + 1))
                    elif visit and entry.is_file():
                        visit(entry.name, rel)
        except OSError:
            found.setdefault("scan incomplete", rel or ".")
    return found


def scan(install_path: str, versions: bool = True, exes: Optional[List[str]] = None) -> Dict:
    """{"dlls": [{family, name, what, path, version, product_version}], "anticheat": [{name, path}],
    "optiscaler": [paths]} for one game folder."""
    dlls: List[Dict] = []
    opti: List[str] = []

    def collect(fn, folder):
        lf = fn.lower()
        if lf in UPSCALER_DLLS:
            relpath = os.path.join(folder, fn)
            family, what = UPSCALER_DLLS[lf]
            v = pe.versions(os.path.join(install_path, relpath)) if versions else None
            fv, pv = v or (None, None)
            dlls.append({"family": family, "name": fn, "what": what, "path": relpath, "version": fv,
                         "product_version": pv})
        elif lf in OPTISCALER_MARKERS:
            opti.append(os.path.join(folder, fn))
        elif exes is not None and lf.endswith(".exe"):
            exes.append(os.path.join(folder, fn))

    ac = anticheat(install_path, collect)
    dlls.sort(key=lambda d: (d["family"], d["name"].lower(), d["path"]))
    return {"dlls": dlls, "anticheat": [{"name": k, "path": v} for k, v in sorted(ac.items())], "optiscaler": opti}


def oldest_version(dlls: List[Dict], name: str) -> Optional[str]:
    """The oldest known version among the game's copies of one library (by lower-case name)."""
    vs = [d["version"] for d in dlls if d["name"].lower() == name and d["version"]]
    if not vs:
        return None
    return min(vs, key=lambda v: pe.parse_version(v) or (0,))
