"""The upscaler line in the bottom-right corner of a game: which upscaler runs, on what, at what resolution.

How it is shown: MangoHud in the game (its Vulkan layer, MANGOHUD=1) with a config of the plugin's for that game,
run/overlay-<appid>.conf: legacy_layout=0 (only the listed elements), position=bottom-right, one custom_text
element, drawn left-aligned (hud_elements.cpp, MangoHud 0.8.4), and the window's width for that text. The updater
rewrites the file when the line changes; MangoHud reloads its config file when it changes (notify.cpp, inotify
IN_MODIFY / IN_DELETE_SELF). Its exec element is not used: in the vertical layout it right-aligns its output to a
column of four characters (right_aligned_text, ralign_width), which cuts a longer line off; the horizontal layout
spans the screen's width and starts on the left. Steam's own performance overlay (gamescope's mangoapp, its own
config file) is not touched: both can be on at once. The text keeps to Latin-1 ("->", not an arrow), the glyphs
of ImGui's default range.

OptiScaler logs every input through the same NGX CreateFeature call. Show an input only if named explicitly.
The Proton hook records swaps. The layer's self-test tells us about XMX, not whether the game is upscaling."""

import os
import re
import time
from typing import Dict, List, Optional

from . import gamefiles, optiscaler, steam
from .package import Paths
from .sysutil import atomic_write, mtime

QUALITY = {0: "Performance", 1: "Balanced", 2: "Quality", 3: "Ultra Performance", 4: "Ultra Quality", 5: "DLAA"}

FONT_SIZE = 18


def mangohud_config(text: str) -> str:
    text = " ".join(text.splitlines()).encode("latin-1", "replace").decode("latin-1").strip() or "decky-xess"
    # generous: the box is right-anchored and the text left-aligned in it, so a box too narrow for the text would
    # push it past the screen's right edge (seen in Cyberpunk 2077); a little empty room on the right is harmless
    width = int(len(text) * FONT_SIZE * 0.62) + 32
    return "\n".join([
        "# decky-xess: the upscaler line of one game (MangoHud in the game, rewritten while the game runs)",
        "legacy_layout=0",
        "position=bottom-right",
        "offset_x=-12",
        "offset_y=-8",
        "font_size=%d" % FONT_SIZE,
        "no_small_font",
        "background_alpha=0.6",
        "round_corners=4",
        "table_columns=1",
        "toggle_hud=Shift_R+F12",
        "width=%d" % width,
        "custom_text=%s" % text,
        "",
    ])


_INIT = re.compile(r"Render Resolution: (\d+)x(\d+), Display Resolution (\d+)x(\d+)(?:, Quality: (\d+))?")
_INPUT = re.compile(r"\b(?:active )?input(?: api)?\s*[:=]\s*(DLSS|FSR[23]?)\b", re.I)
_VERSION = re.compile(r"XeSS Version: v?([\d.]+)")
_RELEASE = re.compile(r"ReleaseFeature|Feature released|Destroying feature", re.I)
_SWAP = re.compile(r"XESS=latest: .*libxess\.dll [\d.]+ -> ([\d.]+)", re.I)


def config_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.base, "run", "overlay-%d.conf" % int(appid))


def install(paths: Paths, appid: int) -> str:
    p = config_path(paths, appid)
    atomic_write(p, mangohud_config("decky-xess: starting"), 0o600)
    return p


class OptiLog:
    def __init__(self):
        self.inode = None
        self.offset = 0
        self.partial = b""
        self.version = None
        self.feature = None
        self.created = None
        self.upscalers = optiscaler.Features()

    def feed(self, ln, now):
        if self.upscalers.feed(ln):
            self.feature = {}
            self.created = now  # first seen, not the timestamp of the last write to this log
        elif _RELEASE.search(ln):
            self.feature = self.created = None
        version = _VERSION.search(ln)
        if version:  # DX11 can log the version only once, before creating any feature.
            self.version = version[1]
        if self.feature is None:
            return
        if self.version:
            self.feature["version"] = self.version
        sizes = _INIT.search(ln)
        if sizes:
            self.feature.update(render=(int(sizes[1]), int(sizes[2])), display=(int(sizes[3]), int(sizes[4])),
                                quality=QUALITY.get(int(sizes[5] or -1)))
        source = _INPUT.search(ln)
        if source:
            self.feature["input"] = source[1].upper()

    def read(self, path, now):
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            if self.inode != st.st_ino or st.st_size < self.offset:
                self.__init__()
                self.inode = st.st_ino
            f.seek(self.offset)
            for chunk in f:
                ln = self.partial + chunk
                if ln.endswith(b"\n"):
                    self.feed(ln.decode("utf-8", "replace"), now)
                    self.partial = b""
                else:
                    self.partial = ln
            self.offset = f.tell()


def parse_optiscaler(text: str) -> Optional[Dict]:
    log = OptiLog()
    for ln in text.splitlines():
        log.feed(ln, 0)
    return log.feature


def _mode(compatdata, start, now, created=None):
    if compatdata:
        root = os.path.join(compatdata, "pfx", "drive_c", "igdext_kernels")
        if any((mtime(os.path.join(root, name)) or 0) >= start for name in
               ("compile_failed.txt", "compile_failed_heap.txt")):
            return "DP4a"
        if (mtime(os.path.join(root, "anv_canary")) or 0) >= start:
            return "XMX"
        if created is not None and now - created >= 8:
            return "DP4a"
    return "checking"


def _hook(cache, appid, start):
    path = os.path.join(cache, "hook-%d.log" % int(appid))
    if (mtime(path) or 0) < start:
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        # The hook appends runs (rotated at 200 KiB), each beginning with a == header.
        return f.read().rsplit("\n== ", 1)[-1]


def line(appid: int, start: float, conf: Dict[str, str], install_path: Optional[str], compatdata: Optional[str],
         cache_dir: str, dlls: Optional[List[Dict]] = None, now: Optional[float] = None,
         tail: Optional[OptiLog] = None) -> str:
    now = now or time.time()
    if conf.get("INJECT") == "1" and conf.get("INJECT_DIR"):
        log = os.path.join(conf["INJECT_DIR"], "OptiScaler.log")
        t = mtime(log)
        if not t or t < start:
            return "OptiScaler: starting"
        tail = tail or OptiLog()
        tail.read(log, now)
        info = tail.feature
        if info is None:
            return "waiting for DLSS/FSR"
        source = info["input"] + " -> " if info.get("input") else ""
        used = tail.upscalers.result()
        if used and not used["xess"]:
            parts = [source + used["label"], "not XeSS"]
        else:
            parts = [(source + "XeSS " + info.get("version", "")).strip(), _mode(compatdata, start, now, tail.created)]
        if info.get("render"):
            parts.append("%d\u00d7%d -> %d\u00d7%d" % (info["render"] + info["display"]))
        return " \u00b7 ".join(parts)
    mode = _mode(compatdata, start, now)
    hook = _hook(cache_dir, appid, start)
    if conf.get("FSR") == "xess":
        if not re.search(r"^FSR: .*?(?:->|upscaler) XeSS SR", hook, re.M):
            return "FSR -> XeSS requested"
        n = conf.get("XESS_FG")
        fg = n in ("2", "3", "4") and re.search(r"^FSR: .*?(?:->|frame generation) XeSS-FG", hook, re.M)
        return "FSR -> XeSS%s · %s" % (" (+FG %s×)" % n if fg else "", mode)
    versions = _SWAP.findall(hook) or [d["version"] for d in dlls or [] if d["name"].lower() == "libxess.dll"]
    if not versions:
        return "XeSS not detected"
    version = versions[0] if len(set(versions)) == 1 else None
    return "XeSS%s · %s" % (" " + version if version else "", mode)


def run_updater(paths: Paths, appid: int, pid: int, steam_root: Optional[str], interval: float = 1.0,
                limit: float = 86400, sleep=time.sleep, start=None, fg=None) -> None:
    """Keeps the line current while the game's process lives."""
    from .state import conf_path, read_conf
    start = start or time.time()
    conf = read_conf(conf_path(paths, appid))
    if fg is not None:
        conf["XESS_FG"] = fg  # the launch options can override the panel
    out = install(paths, appid)
    tail = OptiLog()
    game = steam.find_game(steam_root, appid) if steam_root else None
    native = conf.get("INJECT") != "1" and conf.get("FSR") != "xess"
    dlls = gamefiles.scan(game["install_path"], versions=True)["dlls"] if game and native else []
    last = None
    while time.time() - start < limit:
        try:
            text = line(appid, start, conf, game and game["install_path"], game and game["compatdata"],
                        paths.cache, dlls, tail=tail)
        except OSError:
            text = "decky-xess: no status"
        if text != last:
            atomic_write(out, mangohud_config(text), 0o600)
            last = text
        if not os.path.exists("/proc/%d" % pid):
            break
        sleep(interval)
