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

Where the facts come from:
- a game with OptiScaler: OptiScaler's log, whose IFeature::SetInitParameters line names the render and display
  resolution and the quality (NVSDK_NGX_PerfQuality_Value: every OptiScaler input, DLSS, FSR 2/3, FFX API and XeSS,
  sets that value, inputs/*.cpp of 0.9.5), and XeSSProxy::Version the XeSS version. Its FPS overlay names the
  input and the upscaler but no resolution (menu_common.cpp), so the log is the source. The input the game
  offers is named from the game's own libraries (DLSS, FSR): OptiScaler logs every input's feature through the
  same NVSDK_NGX_D3D12_CreateFeature line.
- a game with its own XeSS: neither the shim, the layer nor XeSS log the resolutions, so the line names the XeSS
  version (the Proton hook's swap line, else the game's libxess.dll) and says that the size is not reported.
- XMX or DP4a: the layer writes drive_c/igdext_kernels/anv_canary when it answers XeSS's self-test; one written
  after the start means XMX, none some seconds after XeSS started means DP4a."""

import os
import re
import time
from typing import Dict, List, Optional

from . import gamefiles, steam
from .package import Paths
from .sysutil import atomic_write, mtime

QUALITY = {0: "Performance", 1: "Balanced", 2: "Quality", 3: "Ultra Performance", 4: "Ultra Quality", 5: "DLAA"}

FONT_SIZE = 16


def mangohud_config(text: str) -> str:
    text = text.replace("\n", " ").strip() or "decky-xess"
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
        "background_alpha=0.35",
        "round_corners=4",
        "table_columns=1",
        "toggle_hud=Shift_R+F12",
        "width=%d" % width,
        "custom_text=%s" % text,
        "",
    ])


_CREATE = "Creating new xess upscaler"
_INIT = re.compile(r"Render Resolution: (\d+)x(\d+), Display Resolution (\d+)x(\d+), Quality: (\d+)")
_VERSION = re.compile(r"XeSS Version: v?([\d.]+)")
_RELEASE = re.compile(r"ReleaseFeature|Feature released|Destroying feature", re.I)
_SWAP = re.compile(r"XESS=latest: \S*libxess\.dll ([\d.]+) -> ([\d.]+)")


def config_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.base, "run", "overlay-%d.conf" % int(appid))


def install(paths: Paths, appid: int) -> str:
    p = config_path(paths, appid)
    atomic_write(p, mangohud_config("decky-xess: starting"), 0o600)
    return p


def parse_optiscaler(text: str) -> Optional[Dict]:
    """The last upscaler OptiScaler created in this log, or None (none created, or released since)."""
    lines = text.splitlines()
    last = max((i for i, ln in enumerate(lines) if _CREATE in ln), default=None)
    if last is None:
        return None
    if any(_RELEASE.search(ln) for ln in lines[last + 1:]):
        return None
    out: Dict = {}
    for ln in lines[last:]:
        m = _INIT.search(ln)
        if m and "render" not in out:
            out.update(render=(int(m.group(1)), int(m.group(2))), display=(int(m.group(3)), int(m.group(4))),
                       quality=QUALITY.get(int(m.group(5))))
        m = _VERSION.search(ln)
        if m and "version" not in out:
            out["version"] = m.group(1)
    if "version" not in out:
        # OptiScaler's DX11 path logs the XeSS version once, before the feature (God of War, 2026-12-20)
        versions = [m.group(1) for m in (_VERSION.search(ln) for ln in lines[:last]) if m]
        if versions:
            out["version"] = versions[-1]
    return out


def input_name(dlls: List[Dict]) -> str:
    fams = {d["family"] for d in dlls}
    names = [n for f, n in (("dlss", "DLSS"), ("fsr", "FSR")) if f in fams]
    return "/".join(names) if names else "Upscaler"


def _mode(start: float, canary: Optional[float], since: Optional[float], now: float) -> str:
    if canary and canary >= start - 2:
        return "XMX"
    if since and now - since > 8:
        return "DP4a"
    return "starting"


def line(appid: int, start: float, conf: Dict[str, str], install_path: Optional[str], compatdata: Optional[str],
         cache_dir: str, dlls: Optional[List[Dict]] = None, now: Optional[float] = None) -> str:
    now = now or time.time()
    canary = mtime(os.path.join(compatdata, "pfx", "drive_c", "igdext_kernels", "anv_canary")) if compatdata else None
    if conf.get("INJECT") == "1" and conf.get("INJECT_DIR"):
        log = os.path.join(conf["INJECT_DIR"], "OptiScaler.log")
        t = mtime(log)
        if not t or t < start - 5:
            return "OptiScaler: starting"
        with open(log, encoding="utf-8", errors="replace") as f:
            info = parse_optiscaler(f.read())
        if not info:
            return "no upscaler running (OptiScaler)"
        head = "%s -> XeSS %s" % (input_name(dlls or []), info.get("version", ""))
        parts = ["%s (%s)" % (head.strip(), _mode(start, canary, t, now))]
        if info.get("quality"):
            parts.append(info["quality"])
        if info.get("render"):
            parts.append("%d\u00d7%d -> %d\u00d7%d" % (info["render"] + info["display"]))
        return " \u00b7 ".join(parts)
    mode = "XMX" if canary and canary >= start - 2 else "DP4a or not started"
    if conf.get("FSR") == "xess":
        return "FSR -> XeSS (%s)" % mode
    libs = [d for d in (dlls or []) if d["name"].lower() == "libxess.dll"]
    if not libs:
        return "no XeSS in this game"
    version = gamefiles.oldest_version(dlls or [], "libxess.dll")
    hook = os.path.join(cache_dir, "hook-%d.log" % int(appid))
    if (mtime(hook) or 0) >= start - 5:
        with open(hook, encoding="utf-8", errors="replace") as f:
            swaps = _SWAP.findall(f.read())
        if swaps:
            version = swaps[-1][1]
    return "XeSS %s (%s) \u00b7 size n/a" % (version or "", mode)


def run_updater(paths: Paths, appid: int, pid: int, steam_root: Optional[str], interval: float = 1.0,
                limit: float = 86400, sleep=time.sleep) -> None:
    """Keeps the line current while the game's process lives."""
    from .state import conf_path, read_conf
    start = time.time()
    conf = read_conf(conf_path(paths, appid))
    game = steam.find_game(steam_root, appid) if steam_root else None
    dlls = gamefiles.scan(game["install_path"], versions=True)["dlls"] if game else []
    out = config_path(paths, appid)
    last = None
    while time.time() - start < limit:
        try:
            text = line(appid, start, conf, game and game["install_path"], game and game["compatdata"],
                        paths.cache, dlls)
        except OSError:
            text = "decky-xess: no status"
        if text != last:
            atomic_write(out, mangohud_config(text), 0o600)
            last = text
        if not os.path.exists("/proc/%d" % pid):
            break
        sleep(interval)
