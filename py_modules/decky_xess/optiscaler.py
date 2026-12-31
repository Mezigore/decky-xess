"""XeSS in place of a game's DLSS, FSR or old XeSS: OptiScaler as the game's dxgi.dll, set to XeSS on XMX.

OptiScaler (GPL-3.0) and OptiPatcher (MIT) are downloaded from their GitHub releases at run time, pinned by
version and sha256, never bundled. In the game folder: OptiScaler.dll as dxgi.dll, an OptiScaler.ini with
Dx12Upscaler=xess, GPU spoofing off ([Spoofing] Dxgi=false: with OptiScaler's default NVIDIA spoofing XeSS sees
an NVIDIA GPU and falls back to DP4a, per xess-xmx-linux's README), frame generation off and a log; libxess.dll
from OptiScaler's archive if missing or known older; OptiPatcher in plugins/ for the games it lists (DLSS
inputs without spoofing). Wine loads the proxy with WINEDLLOVERRIDES=dxgi=n,b (the launch wrapper sets it).
Every file goes into the manifest, so undo removes exactly what was added and puts back what was replaced."""

import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from typing import Dict, List, Optional

from . import gamefiles, installer, pe
from .package import Paths
from .sysutil import atomic_write, run, sha256_file

OPTISCALER = {
    "name": "OptiScaler",
    "version": "0.9.5",
    "url": "https://github.com/optiscaler/OptiScaler/releases/download/v0.9.5/Optiscaler_0.9.5-final.20261116.7z",
    "sha256": "77e3ed76bed04e1fb32bacb5a72799ff172f3da22ed5231c0cf3e84fe6761662",
    "size": 70418897,
    "top": "OptiScaler-0.9.5",
}
OPTIPATCHER = {
    "name": "OptiPatcher",
    "version": "v0.42",
    "url": "https://github.com/optiscaler/OptiPatcher/releases/download/v0.42/OptiPatcher_v0.42.asi",
    "sha256": "2a6e033aeda72d63281889480b2380da830530cf6e1e448e2056d451ade75f1b",
    "size": 107520,
    "top": "OptiPatcher-v0.42",
}
# games of OptiPatcher's GameSupport.md (DLSS exposed without spoofing) that the plugin knows by Steam app id
OPTIPATCHER_GAMES = {1182900: "A Plague Tale: Requiem"}

# file names OptiScaler (or another tool) loads as from a game folder; one already there means another tool
PROXY_NAMES = ("dxgi.dll", "winmm.dll", "version.dll", "dbghelp.dll", "d3d12.dll", "wininet.dll", "winhttp.dll",
               "optiscaler.asi")
OTHER_MARKERS = ("optiscaler.ini", "optiscaler.dll", "optiscaler.log", "nvngx.dll", "fakenvapi.dll", "fakenvapi.ini",
                 "nvapi64.dll")
BRIDGE = "libxess_dx11.dll"

INI_SETTINGS = [
    ("Upscalers", "Dx12Upscaler", "xess"),
    ("FrameGen", "Enabled", "false"),
    ("FrameGen", "FGInput", "nofg"),
    ("FrameGen", "FGOutput", "nofg"),
    ("Spoofing", "Dxgi", "false"),
    ("Log", "LogToFile", "true"),
    ("Log", "LogLevel", "2"),
]

_SKIP_EXE = re.compile(r"unins|setup|redist|dxsetup|crash|report|launcher|easyanticheat|start_protected|"
                       r"beservice|battleye|dotnet|prereq|helper|cefprocess|webhelper|vc_?redist", re.I)


def scope(appid: int) -> str:
    return "inject:%d" % int(appid)


def tool_dirs(paths: Paths) -> Dict[str, str]:
    return {"optiscaler": os.path.join(paths.base, "tools", OPTISCALER["top"]),
            "optipatcher": os.path.join(paths.base, "tools", OPTIPATCHER["top"], "OptiPatcher.asi")}


def _has_optiscaler(folder: str) -> bool:
    return all(os.path.isfile(os.path.join(folder, f)) for f in
               ("OptiScaler.dll", "OptiScaler.ini", "libxess.dll", "fakenvapi.dll", "fakenvapi.ini"))


def tools_state(paths: Paths) -> Dict:
    d = tool_dirs(paths)
    opti = d["optiscaler"]
    patcher = d["optipatcher"] if os.path.isfile(d["optipatcher"]) else None
    ok = _has_optiscaler(opti)
    return {"optiscaler": opti if ok and patcher else None, "optiscaler_version": OPTISCALER["version"],
            "optipatcher": patcher,
            "optipatcher_version": OPTIPATCHER["version"],
            "libxess": pe.file_version(os.path.join(opti, "libxess.dll")) if ok else None}


def fetch_tools(paths: Paths, fetch=None, runner=run, specs=None, progress=None) -> Dict:
    """OptiScaler's archive (7-Zip; unpacked with the system's 7z) and OptiPatcher, both checked by sha256."""
    opti_spec, patcher_spec = specs or (OPTISCALER, OPTIPATCHER)
    d = tool_dirs(paths)
    if not _has_optiscaler(d["optiscaler"]):
        install_optiscaler(paths, fetch, runner, opti_spec, progress)
    if not tools_state(paths)["optipatcher"]:
        install_optipatcher(paths, fetch, patcher_spec, progress)
    return tools_state(paths)


def install_optiscaler(paths: Paths, fetch=None, runner=run, spec=OPTISCALER, progress=None) -> str:
    """OptiScaler's verified archive (a cached copy with the right digest is used again) unpacked into a staging
    folder, checked, then in place of the installed folder."""
    dest = tool_dirs(paths)["optiscaler"]
    archive = installer.download(spec, paths.downloads, fetch,
                                 lambda done, total: progress and progress("OptiScaler", done, total))
    if progress:
        progress("Unpacking OptiScaler")
    staging = dest + ".staging"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    try:
        rc, out = runner(["7z", "x", "-y", "-bd", "-o" + staging, archive], timeout=600)
        if rc != 0 or not _has_optiscaler(staging):
            raise installer.SetupError("unpacking OptiScaler failed (7z exit %d): %s" % (rc, out.strip()[-300:]))
        for root, dirs, files in os.walk(staging):
            for name in dirs + files:
                p = os.path.join(root, name)
                if os.path.islink(p) or not os.path.realpath(p).startswith(os.path.realpath(staging) + os.sep):
                    raise installer.SetupError("unexpected entry in OptiScaler's archive: %s" % name)
        installer.swap_dir(staging, dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dest


def install_optipatcher(paths: Paths, fetch=None, spec=OPTIPATCHER, progress=None) -> str:
    """OptiPatcher's verified .asi, replaced in one step."""
    dest = tool_dirs(paths)["optipatcher"]
    asi = installer.download(spec, paths.downloads, fetch,
                             lambda done, total: progress and progress("OptiPatcher", done, total))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".decky-xess-new"
    try:
        shutil.copyfile(asi, tmp)
        if sha256_file(tmp) != spec["sha256"]:
            raise installer.SetupError("OptiPatcher's copy differs from %s; nothing changed" % spec["version"])
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dest


def exe_candidates(install_path: str, max_depth: int = 6, *, exes: Optional[List[str]] = None) -> List[Dict]:
    """Folders with the game's executable, the likeliest first: Unreal's *-Win64-Shipping.exe, then by size."""
    out = []
    if exes is None:
        exes = []
        gamefiles.scan(install_path, versions=False, exes=exes)
    for path in exes:
        rel, f = os.path.split(path)
        if path.count(os.sep) > max_depth or _SKIP_EXE.search(f):
            continue
        p = os.path.join(install_path, path)
        try:
            if os.path.islink(p):
                continue
            st = os.stat(p)
        except OSError:
            continue
        out.append({"dir": rel, "exe": f, "size": st.st_size,
                    "stamp": "%d:%d" % (st.st_size, st.st_mtime_ns),
                    "shipping": f.lower().endswith("-win64-shipping.exe")})
    out.sort(key=lambda c: (not c["shipping"], -c["size"], c["dir"], c["exe"]))
    return out


def set_ini(text: str, section: str, key: str, value: str) -> str:
    """key=value in [section] of an ini text, every other line as it was."""
    lines = text.splitlines(True)
    start = None
    for i, ln in enumerate(lines):
        if ln.strip().lower() == "[%s]" % section.lower():
            start = i
            break
    if start is None:
        sep = "" if not text or text.endswith("\n") else "\n"
        return text + sep + "[%s]\n%s=%s\n" % (section, key, value)
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].lstrip().startswith("["):
            end = j
            break
    for j in range(start + 1, end):
        k = lines[j].split("=", 1)[0].strip()
        if "=" in lines[j] and not lines[j].lstrip().startswith(";") and k.lower() == key.lower():
            nl = "\r\n" if lines[j].endswith("\r\n") else "\n"
            lines[j] = "%s=%s%s" % (k, value, nl)
            return "".join(lines)
    lines.insert(start + 1, "%s=%s\n" % (key, value))
    return "".join(lines)


def ini_value(text: str, section: str, key: str) -> Optional[str]:
    cur = None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("["):
            cur = s.strip("[]").lower()
        elif cur == section.lower() and "=" in s and not s.startswith(";"):
            k, v = s.split("=", 1)
            if k.strip().lower() == key.lower():
                return v.strip()
    return None


def ini_for(template: str, optipatcher: bool, dx11: bool = False, spoof: bool = False,
            extra: Optional[List] = None) -> str:
    """extra: a profile's own (section, key, value) settings."""
    text = template
    for section, key, value in list(INI_SETTINGS) + [tuple(x) for x in extra or []]:
        text = set_ini(text, section, key, value)
    if dx11:
        # native DX11 XeSS through xess-xmx-linux's D3D11 -> D3D12 bridge (the game folder's libxess_dx11.dll);
        # Intel's own libxess_dx11.dll does nothing under Proton (xess-xmx-linux docs/games.md)
        text = set_ini(text, "Upscalers", "Dx11Upscaler", "xess")
    if spoof:
        text = set_ini(text, "Spoofing", "Dxgi", "true")
    return set_ini(text, "Plugins", "LoadAsiPlugins", "true" if optipatcher else "false")


# What a game needs, by its executable's lower-case name. fakenvapi: OptiScaler 0.9.5 answers the game's nvapi64.dll
# with the fakenvapi.dll next to it (games ask NVAPI whether DLSS is there); spoof: GPU spoofing ([Spoofing]
# Dxgi=true) shows DLSS in games that hide it from other vendors (only on by default for Horizon; flicker reported
# for Horizon Zero Dawn on AMD and Intel, OptiScaler issue #38), always with fakenvapi (needs_fakenvapi).
PROFILES = {
    "gow.exe": {"fakenvapi": True, "spoof": False, "api": "dx11",
                "note": "God of War: fakenvapi for the DLSS inputs, no spoofing (OptiScaler's wiki)"},
    # tested 2026-12-20 (exe 1.0.11.14): with fakenvapi and Dxgi=false the game never initialised DLSS; with
    # Dxgi=true it offered DLSS and OptiScaler created XeSS
    "horizonzerodawn.exe": {"fakenvapi": True, "spoof": True, "api": "dx12",
                            "note": "Horizon Zero Dawn needs it: DLSS shows only with spoofing. Foliage may flicker."},
    # FSR 2 linked into the executable, which exports its API (ffxFsr2ContextCreate ...): OptiScaler's FSR 2
    # inputs find it there; its wiki page: XeSS needs auto exposure, Dxgi=false on Intel
    "thecallistoprotocol-win64-shipping.exe": {"ini": [("InitFlags", "AutoExposure", "true")],
                                               "note": "The Callisto Protocol: FSR 2 from the game's executable; "
                                                       "XeSS with auto exposure (OptiScaler's wiki)"},
}

_NEEDLES = {
    "ngx": b"NVSDK_NGX",
    "ngx_d3d11": b"NVSDK_NGX_D3D11_Init",
    "ngx_d3d12": b"NVSDK_NGX_D3D12_Init",
    "streamline": b"sl.interposer.dll",
    "nvapi": b"nvapi64.dll",
    "d3d11": b"D3D11CreateDevice",
    "d3d12": b"D3D12CreateDevice",
    # FSR 2/3 linked into the executable: the API's names are there when it exports them (Unreal's FSR plugin)
    "ffx_fsr2": b"ffxFsr2ContextCreate",
    "ffx_fsr3": b"ffxFsr3UpscalerContextCreate",
}


_scan_cache: Dict[tuple, Dict[str, bool]] = {}


def scan_exe(path: str, limit: int = 512 << 20) -> Dict[str, bool]:
    """Which of _NEEDLES the executable holds (its imports and strings), in one pass; kept per file version."""
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
    except OSError:
        key = None
    if key in _scan_cache:
        return dict(_scan_cache[key])
    found = {k: False for k in _NEEDLES}
    keep = max(len(n) for n in _NEEDLES.values())
    try:
        with open(path, "rb") as f:
            tail, read = b"", 0
            while read < limit:
                chunk = f.read(4 << 20)
                if not chunk:
                    break
                read += len(chunk)
                buf = tail + chunk
                low = buf.lower()
                for k, n in _NEEDLES.items():
                    if not found[k] and (n in buf or (k == "nvapi" and n in low)):
                        found[k] = True
                tail = buf[-keep:]
    except OSError:
        pass
    if key:
        _scan_cache[key] = dict(found)
    return found


API_TEXT = {"dx11": "DX11", "dx12": "DX12", "dx11+dx12": "DX11 + DX12"}


def needs_fakenvapi(plan: Dict) -> bool:
    """GPU spoofing always brings fakenvapi: a game that takes the GPU for NVIDIA's loads nvapi64.dll, and without
    fakenvapi every load fails and it tries again (Alone in the Dark, 2026-12-31: about 800 a second, 3.9 fps;
    120 fps with fakenvapi)."""
    return bool(plan.get("fakenvapi") or plan.get("spoof"))


def plan_for(exe: str, appid: Optional[int] = None, spoof: Optional[bool] = None) -> Dict:
    """What injection a game gets: its profile, else what its executable shows. An executable that names both
    APIs, or neither, gets both: Unreal Engine 4 executables hold D3D11CreateDevice and D3D12CreateDevice and run
    DirectX 11 by default (Alone in the Dark, 2026-12-28), and DirectX 11 without Dx11Upscaler=xess and the bridge
    is OptiScaler's FSR 2.2."""
    name = os.path.basename(exe).lower()
    found = scan_exe(exe) if os.path.isfile(exe) else {k: False for k in _NEEDLES}
    prof = PROFILES.get(name, {})
    d3d11 = found["d3d11"] or found["ngx_d3d11"]
    d3d12 = found["d3d12"] or found["ngx_d3d12"]
    if prof.get("api"):
        api = prof["api"]
    elif d3d11 == d3d12:
        api = "dx11+dx12"
    else:
        api = "dx11" if d3d11 else "dx12"
    plan = {
        "exe": name, "api": api, "api_text": API_TEXT[api], "found": found, "profile": bool(prof),
        "note": prof.get("note"),
        "fakenvapi": prof.get("fakenvapi", found["nvapi"] and not found["streamline"]),
        "spoof": bool(prof.get("spoof", False) if spoof is None else spoof),
        "optipatcher": appid in OPTIPATCHER_GAMES if appid is not None else False,
        "ini": [list(x) for x in prof.get("ini", [])],
    }
    plan["fakenvapi"] = needs_fakenvapi(plan)
    # DirectX 11 needs Dx11Upscaler=xess and the bridge; Dx12Upscaler=xess is always set
    plan["dx11"] = api in ("dx11", "dx11+dx12")
    return plan


def foreign(game_dir: str, ours: List[str], bridge: bool = False) -> List[str]:
    """Files of another proxy-DLL tool (or another OptiScaler) in the game folder; with bridge, also a
    libxess_dx11.dll the plugin did not put there (the bridge would replace it)."""
    found = []
    try:
        names = os.listdir(game_dir)
    except OSError:
        return found
    watch = PROXY_NAMES + OTHER_MARKERS + ((BRIDGE.lower(),) if bridge else ())
    for n in names:
        p = os.path.join(game_dir, n)
        if n.lower() in watch and p not in ours:
            found.append(n)
    return sorted(found)


def conflict_text(other: List[str]) -> str:
    if any(n.lower() == BRIDGE.lower() for n in other):
        return ("the game folder has its own %s: XeSS on DirectX 11 needs that name for xess-xmx-linux's bridge; "
                "nothing changed" % BRIDGE)
    return "the game folder has %s already (another OptiScaler or proxy DLL tool); nothing changed" % ", ".join(other)


@contextmanager
def editing(m: installer.Manifest, appid: int, old_dir: str):
    """The normal setup rollback covers additions. Also cover edits and removals, including restored originals.
    Writes and undo replace or unlink files, so links keep the old bytes without copying the DLLs or logs."""
    sc = scope(appid)
    before = list(m.actions)
    with tempfile.TemporaryDirectory(dir=old_dir, prefix=".decky-xess-") as tmp:
        saved = {}
        dirs = []
        for a in m.scoped(sc):
            path = a["path"]
            if a["kind"] == "mkdir":
                if os.path.isdir(path):
                    dirs.append(path)
                continue
            if not a.get("owned") and os.path.isfile(path) and sha256_file(path) != a["sha256"]:
                raise installer.SetupError("Game files changed. Switch off XeSS in place of DLSS/FSR first.")
            for p in (path, a.get("backup")):
                if not p:
                    continue
                if not os.path.isfile(p):
                    if p != path:
                        raise installer.SetupError("Missing original: " + p)
                    saved[p] = None
                    continue
                saved[p] = os.path.join(tmp, str(len(saved)))
                os.link(p, saved[p])
        try:
            yield
        except Exception:
            installer.undo(m, sc, match=lambda a: a["path"] not in saved and a["path"] not in dirs, rollback=True)
            for d in dirs:
                os.makedirs(d, exist_ok=True)
            for path, copy in saved.items():
                if copy:
                    os.replace(copy, path)
                elif os.path.isfile(path):
                    os.unlink(path)
            m.actions = before
            m.save()
            raise


def prune(m, appid, dest, plan, patcher):
    """Undo only files no longer in the plan. In particular, restore any original D3D11 bridge."""
    keep = {"dxgi.dll", "OptiScaler.ini", "OptiScaler.log", "libxess.dll"}
    if plan["dx11"]:
        keep.add("libxess_dx11.dll")
    if needs_fakenvapi(plan):
        keep.update(("fakenvapi.dll", "fakenvapi.ini", "fakenvapi.log"))
    if patcher:
        keep.update(("plugins", "plugins/OptiPatcher.asi"))
    installer.undo(m, scope(appid), match=lambda a: os.path.relpath(a["path"], dest) not in keep)


def inject(paths: Paths, appid: int, install_path: str, exe_dir: str, anticheat: List[Dict],
           optipatcher: bool, m: installer.Manifest, plan: Optional[Dict] = None,
           bridge: Optional[str] = None, previous_exe: Optional[str] = None) -> Dict:
    """plan: plan_for()'s fakenvapi, dx11 and spoof; bridge: xess-xmx-linux's dx11bridge/libxess_dx11.dll."""
    plan = plan or {}
    sc = scope(appid)
    if anticheat:
        raise installer.SetupError("anti-cheat found (%s): no DLL injection in this game"
                                   % ", ".join(a["name"] for a in anticheat))
    d = os.path.realpath(os.path.join(install_path, exe_dir))
    if os.path.commonpath([d, os.path.realpath(install_path)]) != os.path.realpath(install_path) or not os.path.isdir(d):
        raise installer.SetupError("game folder %r not found" % exe_dir)
    tools = tools_state(paths)
    if optipatcher and not tools["optipatcher"]:
        raise installer.SetupError("OptiPatcher missing: set up OptiScaler in the plugin again")
    if not tools["optiscaler"]:
        raise installer.SetupError("set up OptiScaler in the plugin first")
    if plan.get("dx11") and not (bridge and os.path.isfile(bridge)):
        raise installer.SetupError("a DirectX 11 game needs xess-xmx-linux's D3D11 bridge: set up xess-xmx-linux")
    ours = [a["path"] for a in m.scoped(sc)]
    other = foreign(d, ours, bool(plan.get("dx11")))
    if other:
        raise installer.SetupError(conflict_text(other))
    src = tools["optiscaler"]
    done = []
    installer.put_file(os.path.join(src, "OptiScaler.dll"), os.path.join(d, "dxgi.dll"), sc, m)
    done.append("dxgi.dll")
    ini_path = os.path.join(d, "OptiScaler.ini")
    existing = ini_path in ours and os.path.isfile(ini_path)
    with open(ini_path if existing else os.path.join(src, "OptiScaler.ini"), encoding="utf-8", errors="replace") as f:
        text = f.read()
    if existing and previous_exe is not None and previous_exe.lower() != plan["exe"]:
        # Drop the previous profile's overrides, keeping unrelated in-game menu choices.
        for section, key, _ in PROFILES.get(previous_exe.lower(), {}).get("ini", []):
            text = set_ini(text, section, key, "auto")
        if not plan.get("dx11"):
            text = set_ini(text, "Upscalers", "Dx11Upscaler", "auto")
    ini = ini_for(text, optipatcher, bool(plan.get("dx11")), bool(plan.get("spoof")), plan.get("ini"))
    if not existing:
        installer.put_text(ini, ini_path, sc, m)
    elif previous_exe is not None:
        atomic_write(ini_path, ini)
        m.add({"kind": "create", "scope": sc, "path": ini_path, "sha256": sha256_file(ini_path), "owned": True})
    done.append("OptiScaler.ini" + (" (Dx11Upscaler=xess)" if plan.get("dx11") else "") +
                (" (GPU spoofing on)" if plan.get("spoof") else ""))
    lib = os.path.join(d, "libxess.dll")
    mine = tools["libxess"]
    theirs = pe.file_version(lib) if os.path.isfile(lib) else None
    if not os.path.lexists(lib) or (mine and pe.older_than(theirs, mine) is True):
        installer.put_file(os.path.join(src, "libxess.dll"), lib, sc, m)
        done.append("libxess.dll %s" % mine)
    else:
        done.append("the game's libxess.dll %s kept" % (theirs or "(unknown version)"))
    if plan.get("dx11"):
        installer.put_file(bridge, os.path.join(d, BRIDGE), sc, m)
        done.append("%s (xess-xmx-linux's D3D11 bridge)" % BRIDGE)
    if needs_fakenvapi(plan):
        installer.put_file(os.path.join(src, "fakenvapi.dll"), os.path.join(d, "fakenvapi.dll"), sc, m)
        fini = os.path.join(d, "fakenvapi.ini")
        if fini not in ours or not os.path.isfile(fini):
            with open(os.path.join(src, "fakenvapi.ini"), encoding="utf-8", errors="replace") as f:
                installer.put_text(f.read(), fini, sc, m)
        installer.note_generated(os.path.join(d, "fakenvapi.log"), sc, m)
        done.append("fakenvapi.dll, fakenvapi.ini")
    installer.note_generated(os.path.join(d, "OptiScaler.log"), sc, m)
    if optipatcher:
        installer.make_dir(os.path.join(d, "plugins"), sc, m)
        installer.put_file(tools["optipatcher"], os.path.join(d, "plugins", "OptiPatcher.asi"), sc, m)
        done.append("plugins/OptiPatcher.asi")
    return {"dir": d, "files": done}


def uninject(m: installer.Manifest, appid: int) -> List[str]:
    return installer.undo(m, scope(appid))


def injected_dir(m: installer.Manifest, appid: int) -> Optional[str]:
    for a in m.scoped(scope(appid)):
        if os.path.basename(a["path"]).lower() == "dxgi.dll":
            return os.path.dirname(a["path"])
    return None


# OptiScaler 0.9.5's names for its upscalers (Dx11Upscaler, Dx12Upscaler; *_12 run through D3D11on12)
UPSCALERS = {"xess": "XeSS", "xess_12": "XeSS", "fsr21": "FSR 2.1", "fsr21_12": "FSR 2.1", "fsr22": "FSR 2.2",
             "fsr22_12": "FSR 2.2", "fsr31": "FSR 3.1", "fsr31_12": "FSR 3.1", "dlss": "DLSS"}
FALLBACK_REASONS = {"bridge": "DirectX 11 without the bridge", "bridge_failed": "the DirectX 11 bridge did not load",
                    "libxess": "libxess.dll did not load", "init": "XeSS did not start"}

# NVSDK_NGX_D3D11_CreateFeature logs "Creating new <name> feature", NVSDK_NGX_D3D12_CreateFeature "Creating new <name>
# upscaler", a backend change (FeatureProvider_Dx1x::ChangeFeature, also after a failed init) "Creating new <name>
# upscaler"; DLSSD is ray reconstruction, not an upscaler
_CREATED = re.compile(r"Creating new (\w+) (?:feature|upscaler)\b", re.I)
_LOADED = re.compile(r"InitXeSS(Dx11)? LoadResult: (true|false)", re.I)
_INIT_FAILED = re.compile(r"init failed with (\w+) feature", re.I)


class Features:
    """OptiScaler's log, line by line: the super-resolution upscaler it created last and, when that is not XeSS,
    why. FeatureProvider_Dx11/Dx12::GetFeature put FSR (2.2 in DX11, 2.1 in DX12) in place of an XeSS whose library
    did not load without logging it; only XeSSProxy's LoadResult line shows it."""

    def __init__(self):
        self.created: Optional[Dict] = None
        self.loaded: Dict[str, bool] = {}
        self.failed = set()

    def feed(self, ln: str) -> bool:
        """True when the line creates an upscaler."""
        m = _CREATED.search(ln)
        if m and m[1].lower() != "dlssd":
            api = "dx11" if re.search(r"D3D11|Dx11", ln) else "dx12" if re.search(r"D3D12|Dx12", ln) else None
            name = m[1].lower()
            if api == "dx12" and self.created and self.created["api"] == "dx11" and self.created["name"] == name:
                # The DX11 bridge runs XeSS through D3D12: OptiScaler logs that inner upscaler right after the
                # game's D3D11 one (Alone in the Dark, 2026-12-29). The game still runs DX11.
                return True
            self.created = {"name": name, "api": api}
            return True
        m = _LOADED.search(ln)
        if m:
            self.loaded["dx11" if m[1] else "dx12"] = m[2].lower() == "true"
        m = _INIT_FAILED.search(ln)
        if m:
            self.failed.add(m[1].lower())
        return False

    def result(self) -> Optional[Dict]:
        if not self.created:
            return None
        name, api = self.created["name"], self.created["api"]
        not_loaded = api and self.loaded.get(api) is False
        reason = None
        if name == "xess" and not_loaded:
            name, reason = ("fsr22", "bridge") if api == "dx11" else ("fsr21", "libxess")
        elif not name.startswith("xess"):
            reason = ("bridge" if api == "dx11" else "libxess") if not_loaded else \
                "init" if any(n.startswith("xess") for n in self.failed) else None
        return {"name": name, "label": UPSCALERS.get(name, name.upper()), "xess": name.startswith("xess"),
                "api": api, "reason": reason}


def created_upscaler(text: str, game_dir: Optional[str] = None) -> Optional[Dict]:
    """The upscaler OptiScaler created last in a log; with game_dir, "bridge" becomes "bridge_failed" when the
    bridge is in the folder."""
    features = Features()
    for ln in text.splitlines():
        features.feed(ln)
    out = features.result()
    if out and out["reason"] == "bridge" and game_dir and os.path.isfile(os.path.join(game_dir, BRIDGE)):
        out["reason"] = "bridge_failed"
    return out


_API_MARKS = (("dx11", re.compile(r"NVSDK_NGX_D3D11_|InitXeSSDx11|CreateSwapChainForHwnd.*\bDx11\b", re.I)),
              ("dx12", re.compile(r"NVSDK_NGX_D3D12_|CreateSwapChainForHwnd.*\bDx12\b", re.I)))


def observed_api(text: str, created: Optional[Dict] = None) -> Optional[str]:
    """The DirectX version the game ran, from OptiScaler's log: the API of the upscaler it created, else its
    D3D11 or D3D12 calls when the log names only one (Alone in the Dark: creating Dx11 swapchain,
    NVSDK_NGX_D3D11_Init_Ext)."""
    if created and created.get("api"):
        return created["api"]
    seen = {api for ln in text.splitlines() for api, mark in _API_MARKS if mark.search(ln)}
    return seen.pop() if len(seen) == 1 else None


def fallback_text(created: Dict) -> str:
    reason = FALLBACK_REASONS.get(created.get("reason") or "")
    return "OptiScaler used %s, not XeSS%s" % (created["label"], " (%s)" % reason if reason else "")


# OptiScaler logs every LoadLibrary call it hooks. With GPU spoofing a game that keeps asking for nvapi64.dll fills
# the log within minutes (Alone in the Dark, 2026-12-29: 154,065 of 154,298 lines in 5 minutes, 13 MB), which
# pushed the upscaler lines from the first seconds out of a fixed window at the end.
LOG_NOISE = re.compile(rb"LoadLibraryCheck\w* Overrided ")
LOG_SCAN_BYTES = 64 << 20


def _log_text(p: str) -> str:
    """The log without the LoadLibrary noise. Logs above LOG_SCAN_BYTES are read at their start and end only: the
    upscaler is created at the start, a fallback or recreation shows at the end."""
    keep = []
    with open(p, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        spans = [(0, size)] if size <= LOG_SCAN_BYTES else [(0, LOG_SCAN_BYTES // 2),
                                                             (size - LOG_SCAN_BYTES // 2, size)]
        for start, end in spans:
            f.seek(start)
            if start:
                f.readline()
            while f.tell() < end:
                ln = f.readline()
                if not ln:
                    break
                if not LOG_NOISE.search(ln):
                    keep.append(ln)
    return b"".join(keep).decode("utf-8", "replace")


def log_summary(game_dir: Optional[str], limit: int = 8) -> Dict:
    """What OptiScaler's log says about the upscaler: its lines naming XeSS, the upscaler, errors; the upscaler
    it created (created: Features.result(), upscaler: that it is XeSS)."""
    if not game_dir:
        return {"log": None, "lines": [], "xess": False}
    p = os.path.join(game_dir, "OptiScaler.log")
    if not os.path.isfile(p):
        return {"log": None, "lines": [], "xess": False}
    try:
        text = _log_text(p)
    except OSError:
        return {"log": p, "lines": [], "xess": False}
    pick = [ln.strip() for ln in text.splitlines() if re.search(r"xess|upscaler|creating new|error|spoof|"
                                                                r"optipatcher|render resolution", ln, re.I)]
    created = created_upscaler(text, game_dir)
    return {"log": p, "lines": pick[-limit:], "xess": any(re.search(r"xess", ln, re.I) for ln in pick),
            "created": created, "upscaler": bool(created and created["xess"]), "api": observed_api(text, created),
            "ngx_init": bool(re.search(r"NVSDK_NGX_(D3D1[12]|VULKAN)_Init", text)), "mtime": os.path.getmtime(p)}
