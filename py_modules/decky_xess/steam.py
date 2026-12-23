"""Steam's own files: the libraries, installed games, their Proton prefixes and the Protons."""

import glob
import os
import re
from typing import Dict, List, Optional

from . import vdf

# Steam's redistributables; Protons and runtimes are found by their toolmanifest.vdf instead
NOT_GAMES = {228980}


def find_steam_root(home: str) -> Optional[str]:
    for rel in (".local/share/Steam", ".steam/steam", ".steam/root", ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        p = os.path.join(home, rel)
        if os.path.isdir(os.path.join(p, "steamapps")):
            return os.path.realpath(p)
    return None


def libraries(steam_root: str) -> Dict:
    """Include offline libraries and the app IDs Steam still associates with them."""
    if not steam_root:
        return {}
    out = {os.path.realpath(steam_root): set()}
    for rel in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
        data = vdf.load_file(os.path.join(steam_root, rel))
        folders = vdf.get(data, "libraryfolders") if data else None
        if not isinstance(folders, dict):
            continue
        for key, entry in folders.items():
            if isinstance(entry, dict):
                path = vdf.get(entry, "path")
                if isinstance(path, str) and path:
                    out.setdefault(os.path.realpath(path), set()).update(vdf.get(entry, "apps") or {})
            elif key.isdigit() and isinstance(entry, str):
                out.setdefault(os.path.realpath(entry), set())   # old format: "1" "/path"
    return out


def available(lib: str) -> bool:
    apps = os.path.join(lib, "steamapps")
    return os.path.isdir(apps) and os.access(apps, os.R_OK | os.X_OK)


def library_paths(steam_root: str) -> List[str]:
    return [p for p in libraries(steam_root) if available(p)]


def library_of(path: str) -> Optional[str]:
    root, sep, _ = os.path.abspath(path).rpartition("/steamapps/")
    return os.path.realpath(root) if sep else None


def missing_state(libs: Dict, appid: int, paths: List[str]) -> str:
    """A missing manifest alone cannot distinguish an uninstall from an ejected card."""
    known = {p for p, apps in libs.items() if str(appid) in apps}
    for path in paths:
        if path:
            lib = library_of(path)
            if lib not in libs:
                return "library offline"
            known.add(lib)
    if not known:
        return "unknown"
    return "uninstalled" if all(available(p) for p in known) else "library offline"


def _is_tool(install_path: str) -> bool:
    return os.path.isfile(os.path.join(install_path, "toolmanifest.vdf"))


def read_manifest(path: str) -> Optional[Dict[str, str]]:
    data = vdf.load_file(path)
    st = vdf.get(data, "AppState") if data else None
    if not isinstance(st, dict):
        return None
    appid = str(vdf.get(st, "appid") or "")
    if not appid.isdigit():
        m = re.search(r"appmanifest_(\d+)\.acf$", path)
        appid = m.group(1) if m else ""
    if not appid:
        return None
    return {"appid": appid, "name": str(vdf.get(st, "name") or ""), "installdir": str(vdf.get(st, "installdir") or "")}


def find_compatdata(appid: int, libraries: List[str], game_library: Optional[str] = None) -> Optional[str]:
    """compatdata/<appid> with a prefix in it: the game's own library first, then the others (Steam keeps the prefix
    of a moved game where it was made); the newest by config_info when several have one."""
    found = []
    order = ([game_library] if game_library else []) + [lib for lib in libraries if lib != game_library]
    for lib in order:
        p = os.path.join(lib, "steamapps", "compatdata", str(appid))
        if os.path.isdir(os.path.join(p, "pfx")):
            found.append(p)
    if not found:
        return None
    if len(found) == 1:
        return found[0]

    def stamp(p: str) -> float:
        try:
            return os.stat(os.path.join(p, "config_info")).st_mtime
        except OSError:
            return 0.0
    best = max(found, key=stamp)
    return best if stamp(best) > stamp(found[0]) else found[0]


def read_config_info(compatdata: str) -> Optional[Dict[str, str]]:
    """The Proton that ran the prefix last: config_info's first line is its version, the second a folder inside it."""
    try:
        with open(os.path.join(compatdata, "config_info"), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    if len(lines) < 2:
        return None
    version, sub = lines[0].strip(), lines[1].strip()
    proton_dir = None
    for marker in ("/files/share/fonts", "/dist/share/fonts", "/files/", "/dist/"):
        i = sub.find(marker)
        if i > 0:
            proton_dir = sub[:i]
            break
    return {"version": version, "dir": proton_dir or "", "name": os.path.basename(proton_dir) if proton_dir else ""}


def compat_tool_mapping(steam_root: str) -> Dict[str, str]:
    """appid (and "0", the default) -> the compatibility tool chosen in Steam's settings."""
    data = vdf.load_file(os.path.join(steam_root, "config", "config.vdf"))
    m = vdf.get(data, "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping") if data else None
    out: Dict[str, str] = {}
    if isinstance(m, dict):
        for k, v in m.items():
            name = vdf.get(v, "name") if isinstance(v, dict) else None
            if name:
                out[k] = str(name)
    return out


def _game(mf, lib, libraries, expected=None):
    info = read_manifest(mf)
    if not info or not info["installdir"]:
        return None
    appid = int(info["appid"])
    if appid in NOT_GAMES or (expected is not None and appid != expected):
        return None
    install = os.path.join(lib, "steamapps", "common", info["installdir"])
    if not os.path.isdir(install) or _is_tool(install):
        return None
    prefix = find_compatdata(appid, libraries, lib)
    return {"appid": appid, "name": info["name"] or info["installdir"], "library": lib,
            "install_path": install, "manifest": mf, "compatdata": prefix,
            "proton": read_config_info(prefix) if prefix else None}


def scan_games(steam_root: str) -> List[Dict]:
    libraries = library_paths(steam_root)
    games: Dict[int, Dict] = {}
    for lib in libraries:
        for mf in sorted(glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf"))):
            g = _game(mf, lib, libraries)
            if g:
                games.setdefault(g["appid"], g)
    return sorted(games.values(), key=lambda g: g["name"].lower())


def find_game(steam_root: str, appid: int) -> Optional[Dict]:
    libraries = library_paths(steam_root)
    for lib in libraries:
        mf = os.path.join(lib, "steamapps", "appmanifest_%d.acf" % appid)
        g = _game(mf, lib, libraries, appid)
        if g:
            return g
    return None


IGDEXT_IN_PROTON = os.path.join("files", "lib", "wine", "igdext", "x86_64-windows", "igdext64.dll")


def protons(steam_root: str) -> List[str]:
    """Folders of the Protons Steam can run: Valve's in every library and the user's own (compatibilitytools.d)."""
    out = []
    for lib in library_paths(steam_root):
        for p in sorted(glob.glob(os.path.join(lib, "steamapps", "common", "*", "proton"))):
            out.append(os.path.dirname(p))
    for p in sorted(glob.glob(os.path.join(steam_root, "compatibilitytools.d", "*", "proton"))):
        out.append(os.path.dirname(p))
    return out


def tool_dir(steam_root: str, name: str) -> Optional[str]:
    """The folder of a compatibility tool by Steam's internal name: proton_experimental, proton_<N> (Valve's
    "Proton <N>.x"), or a tool in compatibilitytools.d that declares the name in its compatibilitytool.vdf."""
    if not name:
        return None
    if name == "proton_experimental":
        want = ["Proton - Experimental"]
    elif re.fullmatch(r"proton_(\d+)", name):
        n = name.split("_")[1]
        want = ["Proton %s.0" % n, "Proton %s" % n]
    else:
        want = []
    for p in protons(steam_root):
        if os.path.basename(p) in want:
            return p
    for vdf_path in glob.glob(os.path.join(steam_root, "compatibilitytools.d", "*", "compatibilitytool.vdf")):
        tools = vdf.get(vdf.load_file(vdf_path), "compatibilitytools", "compat_tools")
        if isinstance(tools, dict) and name in tools:
            return os.path.dirname(vdf_path)
    if re.fullmatch(r"proton_(\d+)", name):
        n = name.split("_")[1]
        return next((p for p in protons(steam_root) if os.path.basename(p).startswith("Proton %s" % n)), None)
    return None


def tool_display_name(steam_root: str, name: str) -> str:
    """Steam's tool ID is needed for restore, but the player chose a display name."""
    if not name:
        return "Steam's default"
    if name == "proton_experimental":
        return "Proton Experimental"   # as Steam lists it; its folder is "Proton - Experimental"
    folder = tool_dir(steam_root, name)
    if folder:
        data = vdf.load_file(os.path.join(folder, "compatibilitytool.vdf"))
        display = vdf.get(data, "compatibilitytools", "compat_tools", name, "display_name")
        return display if isinstance(display, str) and display else os.path.basename(folder)
    if re.fullmatch(r"proton_\d+", name):
        return "Proton %s.0" % name.split("_")[1]
    return name
