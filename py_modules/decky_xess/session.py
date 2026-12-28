"""The environment Steam starts games with: Steam's own process environment, else ~/.config/environment.d."""

import glob
import os
from typing import Dict, Optional, Tuple

VARS = ("VK_DRIVER_FILES", "VK_ICD_FILENAMES", "VK_ADD_LAYER_PATH", "VK_LOADER_LAYERS_ENABLE", "MESA",
        "DECKY_XESS_SESSION")


def steam_environ(proc: str = "/proc", uid: Optional[int] = None) -> Optional[Dict[str, str]]:
    uid = os.getuid() if uid is None else uid
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return None
    for pid in sorted(pids, key=int):
        d = os.path.join(proc, pid)
        try:
            with open(os.path.join(d, "comm")) as f:
                if f.read().strip() != "steam":
                    continue
            if os.stat(d).st_uid != uid:
                continue
            with open(os.path.join(d, "environ"), "rb") as f:
                raw = f.read()
        except OSError:
            continue
        env = {}
        for item in raw.split(b"\0"):
            k, sep, v = item.partition(b"=")
            if sep:
                env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
        return env
    return None


def in_use(folder: str, proc: str = "/proc", uid: Optional[int] = None) -> bool:
    """Whether a process of the user's has a file of folder open or mapped, or names it in its environment or
    command line (Steam's session environment, a game's layer or driver). True when /proc cannot be read."""
    uid = os.getuid() if uid is None else uid
    # both spellings: on Bazzite /home is a link to /var/home
    needles = {os.path.abspath(folder).encode() + b"/", os.path.realpath(folder).encode() + b"/"}
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return True
    for pid in pids:
        d = os.path.join(proc, pid)
        try:
            if os.stat(d).st_uid != uid:
                continue
        except OSError:
            continue
        for name in ("environ", "cmdline", "maps"):
            try:
                with open(os.path.join(d, name), "rb") as f:
                    data = f.read()
            except OSError:
                continue
            if any(n in data for n in needles):
                return True
    return False


def environment_d(home: str) -> Dict[str, str]:
    env: Dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(home, ".config", "environment.d", "*.conf"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            env[k] = v
    return env


def session_env(home: str, proc: str = "/proc") -> Tuple[Dict[str, str], str]:
    env = steam_environ(proc)
    if env is not None:
        return {k: env[k] for k in VARS if k in env}, "Steam's environment"
    env = environment_d(home)
    return {k: env[k] for k in VARS if k in env}, "environment.d"
