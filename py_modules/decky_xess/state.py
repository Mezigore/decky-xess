"""What the plugin keeps per game (its settings, the launch options before and after) and for itself."""

import glob
import json
import os
import time
from typing import Dict, Optional

from .package import Paths
from .sysutil import atomic_write, write_if_changed

FG_CHOICES = (0, 2, 3, 4)   # 0: the game's own choice; at most 4x (what Intel offers on Windows)
DEFAULT_SETTINGS = {"xmx": False, "fg": 0, "xess_latest": False, "inject": False, "inject_dir": "", "inject_exe": "",
                    "optipatcher": False, "overlay": False, "spoof": False, "fsr_xess": False, "install_path": ""}


def _read_json(path: str) -> Optional[Dict]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def load_plugin_settings(paths: Paths) -> Dict:
    """read_only: the plugin changes nothing (Diagnostics; off by default). last_played: the last game seen running,
so the panel has a game after a Decky restart (absent until one ran)."""
    data = _read_json(paths.settings) or {}
    settings = {"read_only": bool(data.get("read_only", False))}
    appid = data.get("last_played")
    if type(appid) is int and 0 < appid <= 0xffffffff:
        settings["last_played"] = appid
    return settings


def save_plugin_settings(paths: Paths, settings: Dict) -> None:
    atomic_write(paths.settings, json.dumps(settings, indent=2, sort_keys=True) + "\n", 0o600)


def game_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.games, "%d.json" % int(appid))


def conf_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.games, "%d.conf" % int(appid))


def game_ids(paths: Paths):
    ids = set()
    for path in glob.glob(os.path.join(paths.games, "*")):
        name, ext = os.path.splitext(os.path.basename(path))
        if name.isdigit() and ext in (".json", ".conf"):
            ids.add(int(name))
    return sorted(ids)


def load_game(paths: Paths, appid: int) -> Dict:
    path = game_path(paths, appid)
    data = _read_json(path)
    if data is None and os.path.lexists(path):
        raise ValueError("Cannot read game settings: " + path)
    data = data or {}
    s = dict(DEFAULT_SETTINGS)
    s.update({k: v for k, v in (data.get("settings") or {}).items() if k in DEFAULT_SETTINGS})
    if (s["inject"] or s["fsr_xess"]) and not s["install_path"]:
        # Runtime refresh can recover this for an older save without changing the last user edit's time.
        s["install_path"] = data.get("install_path") or read_conf(conf_path(paths, appid)).get("INSTALL_PATH", "")
    data["settings"] = s
    data.setdefault("options", None)
    # the plugin's choice of the game's Intel driver in its launch options (games.set_game_driver), apart from
    # the launch wrapper's record in "options": a driver alone needs no wrapper
    data.setdefault("driver", None)
    data["appid"] = int(appid)
    return data


def pending_options(st: Dict) -> Optional[Dict]:
    """The launch options the plugin wrote and Steam has not confirmed yet: the wrapper's edit first, then the
    driver's (owner)."""
    for owner, record in (("wrapper", st.get("options")), ("driver", st.get("driver"))):
        for key, kind in (("pending", "on"), ("removing", "off")):
            if (record or {}).get(key) is not None:
                return {"kind": kind, "expected": record[key], "owner": owner}
    return None


def check_settings(settings: Dict) -> Dict:
    out = dict(DEFAULT_SETTINGS)
    out["xmx"] = bool(settings.get("xmx", False))
    fg = int(settings.get("fg", 0) or 0)
    if fg not in FG_CHOICES:
        raise ValueError("frame generation must be one of %s (at most 4x)" % (FG_CHOICES,))
    out["fg"] = fg
    out["xess_latest"] = bool(settings.get("xess_latest", False))
    out["inject"] = bool(settings.get("inject", False))
    out["inject_dir"] = str(settings.get("inject_dir") or "")
    out["inject_exe"] = str(settings.get("inject_exe") or "")
    out["install_path"] = str(settings.get("install_path") or "")
    out["optipatcher"] = bool(settings.get("optipatcher", False))
    out["overlay"] = bool(settings.get("overlay", False))
    out["spoof"] = bool(settings.get("spoof", False))
    out["fsr_xess"] = bool(settings.get("fsr_xess", False))
    if "\n" in out["inject_dir"]:
        raise ValueError("game folder with a line break")
    return out


def save_game(paths: Paths, data: Dict) -> None:
    data = dict(data)
    data["updated"] = time.time()
    atomic_write(game_path(paths, data["appid"]), json.dumps(data, indent=2, sort_keys=True) + "\n", 0o600)


def write_conf(paths: Paths, appid: int, settings: Dict, pkg_dir: str, require_xmx: bool = True) -> bool:
    """The file decky-xess-run reads at the game's start: one KEY=value per line, nothing to execute."""
    for v in (pkg_dir, settings.get("inject_dir") or "", settings.get("install_path") or ""):
        if "\n" in v or "\r" in v:
            raise ValueError("path with a line break")
    lines = [
        "# decky-xess settings for app %d, written by the plugin and read by decky-xess-run" % int(appid),
        "XMX=%d" % (1 if settings.get("xmx") else 0),
        "PKG=%s" % pkg_dir,
        "XESS_FG=%s" % (settings["fg"] if settings.get("fg") else ""),
        "XESS=%s" % ("latest" if settings.get("xess_latest") else ""),
        "FSR=%s" % ("xess" if settings.get("fsr_xess") else ""),
        "INJECT=%d" % (1 if settings.get("inject") else 0),
        "INJECT_DIR=%s" % (settings.get("inject_dir") or ""),
        "REQUIRE_XMX=%d" % (1 if require_xmx else 0),
        "OVERLAY=%d" % (1 if settings.get("overlay") else 0),
    ]
    if settings.get("install_path"):
        lines.append("INSTALL_PATH=" + settings["install_path"])
    return write_if_changed(conf_path(paths, appid), "\n".join(lines) + "\n", 0o600, check_mode=True)


def read_conf(path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k] = v
    except OSError:
        pass
    return out


def remove_game(paths: Paths, appid: int) -> None:
    for p in (conf_path(paths, appid),):
        try:
            os.unlink(p)
        except OSError:
            pass
