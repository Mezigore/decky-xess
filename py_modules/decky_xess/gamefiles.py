"""What a game's folder holds: its upscaler libraries (with versions) and anti-cheat."""

import os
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

MAX_DEPTH = 8
MAX_ENTRIES = 200000


def _walk(root: str):
    """(relative folder, folder names, file names), depth-limited, without following links."""
    stack = [("", 0)]
    seen = 0
    while stack:
        rel, depth = stack.pop()
        try:
            it = os.scandir(os.path.join(root, rel) if rel else root)
        except OSError:
            continue
        dirs, files = [], []
        with it:
            for e in it:
                seen += 1
                if seen > MAX_ENTRIES:
                    return
                try:
                    if e.is_dir(follow_symlinks=False):
                        dirs.append(e.name)
                    elif e.is_file():
                        files.append(e.name)
                except OSError:
                    continue
        yield rel, dirs, files
        if depth < MAX_DEPTH:
            for d in sorted(dirs, reverse=True):
                stack.append((os.path.join(rel, d) if rel else d, depth + 1))


def scan(install_path: str, versions: bool = True) -> Dict:
    """{"dlls": [{family, name, what, path, version, product_version}], "anticheat": [{name, path}],
    "optiscaler": [paths]} for one game folder."""
    dlls: List[Dict] = []
    ac: Dict[str, str] = {}
    opti: List[str] = []
    for rel, dirs, files in _walk(install_path):
        for d in dirs:
            ld = d.lower()
            for name, dnames, _f in ANTICHEAT:
                if ld in dnames and name not in ac:
                    ac[name] = os.path.join(rel, d)
        for fn in files:
            lf = fn.lower()
            relpath = os.path.join(rel, fn) if rel else fn
            if lf in UPSCALER_DLLS:
                family, what = UPSCALER_DLLS[lf]
                fv = pv = None
                if versions:
                    v = pe.versions(os.path.join(install_path, relpath))
                    if v:
                        fv, pv = v
                dlls.append({"family": family, "name": fn, "what": what, "path": relpath, "version": fv,
                             "product_version": pv})
            elif lf in OPTISCALER_MARKERS:
                opti.append(relpath)
            for name, _d, fnames in ANTICHEAT:
                if lf in fnames and name not in ac:
                    ac[name] = relpath
    dlls.sort(key=lambda d: (d["family"], d["name"].lower(), d["path"]))
    return {"dlls": dlls, "anticheat": [{"name": k, "path": v} for k, v in sorted(ac.items())], "optiscaler": opti}


def oldest_version(dlls: List[Dict], name: str) -> Optional[str]:
    """The oldest known version among the game's copies of one library (by lower-case name)."""
    vs = [d["version"] for d in dlls if d["name"].lower() == name and d["version"]]
    if not vs:
        return None
    return min(vs, key=lambda v: pe.parse_version(v) or (0,))
