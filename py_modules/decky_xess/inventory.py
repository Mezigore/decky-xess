"""Installed: what the plugin put where, measured on disk. The seven components (the package, the compiler, the XeSS
SDK, OptiScaler, OptiPatcher, the DirectX 11 bridge, AMD's FidelityFX loader), the changes shared by games (launch
helper, Game Mode's session, Protons and prefixes, cached downloads) and one game's files and Steam settings; the
repair of one component and the removal of one independent unit.

Bytes are the logical size of the plugin's own files, each file once (a hard link shared with another part counts
once, a part inside another is counted only as itself); cached downloads are counted apart. Nothing here guesses
from download sizes or pinned versions."""

import glob
import os
import re
import shutil
import stat
import time
from typing import Dict, List, Optional

from . import checks, cleanup, driver, drivers, gamefiles, games, globalmode, installer, launchopts, optiscaler, package, pe, \
    report, session, state, steam, verify
from .games import WriteRefused, require_writes
from .package import PACKAGE
from .sysutil import locked, run, sha256_file

COMPONENT_IDS = ("package", "igc", "sdk", "optiscaler", "optipatcher", "bridge", "ffx")
REMOVAL_UNITS = ("package", "optiscaler", "optipatcher", "ffx")
OPTISCALER_FILES = ("OptiScaler.dll", "OptiScaler.ini", "libxess.dll", "fakenvapi.dll", "fakenvapi.ini")
NESTED = ("igc", "xess", "ffx", package.BRIDGE_DIR)


def _short(path: Optional[str], home: str) -> Optional[str]:
    if not path:
        return path
    return "~" + path[len(home):] if home and (path + "/").startswith(home.rstrip("/") + "/") else path


class Sizer:
    """Logical bytes of regular files, each file (inode) once across everything measured with one Sizer."""

    def __init__(self):
        self.seen = set()

    def _add(self, st) -> int:
        key = (st.st_dev, st.st_ino)
        if not stat.S_ISREG(st.st_mode) or key in self.seen:
            return 0
        self.seen.add(key)
        return st.st_size

    def measure(self, root: str, skip=()) -> Optional[int]:
        """None when root is missing or cannot be read; skip: folders right below root that are measured apart."""
        try:
            st = os.lstat(root)
        except OSError:
            return None
        if not stat.S_ISDIR(st.st_mode):
            return self._add(st)
        if not os.access(root, os.R_OK | os.X_OK):
            return None
        total = 0
        for dirpath, dirs, files in os.walk(root):
            if dirpath == root:
                dirs[:] = [d for d in dirs if d not in skip]
            for name in files:
                try:
                    total += self._add(os.lstat(os.path.join(dirpath, name)))
                except OSError:
                    continue
        return total


def _component(cid, state_="absent", version=None, size=None, path=None, detail=None, repair=False, removal=None,
               update=None) -> Dict:
    return {"id": cid, "version": version, "bytes": size, "state": state_, "path": path, "detail": detail,
            "repair": repair, "removal": removal, "update": update}


def _lines(*parts) -> Optional[str]:
    text = "\n".join(p for p in parts if p)
    return text or None


def _names(users: List[str]) -> str:
    if len(users) > 3:
        return "%s and %d more" % (", ".join(users[:2]), len(users) - 2)
    return ", ".join(users)


def _blocked(users: List[str]) -> Optional[str]:
    return "Used by " + _names(users) if users else None


# --- who needs what -----------------------------------------------------------------------------------------------

def _bridge_needed(ctx, appid: int, st: Dict, m: installer.Manifest, plan: Optional[Dict] = None) -> bool:
    """DirectX 11 for this game's replacement: the plan includes it, the bridge or Dx11Upscaler=xess is in its
    folder, or a run of this executable used DirectX 11 (cheap evidence only without plan)."""
    s = st["settings"]
    if not s["inject"]:
        return False
    if plan and plan.get("dx11"):
        return True
    folder = s["inject_dir"]
    if any(os.path.basename(a["path"]).lower() == optiscaler.BRIDGE for a in m.scoped(optiscaler.scope(appid))):
        return True
    try:
        with open(os.path.join(folder, "OptiScaler.ini"), encoding="utf-8", errors="replace") as f:
            if (optiscaler.ini_value(f.read(), "Upscalers", "Dx11Upscaler") or "").lower() == "xess":
                return True
    except OSError:
        pass
    last = verify.saved_result(ctx.paths, appid)
    ran_exe = (last.get("setup") or {}).get("exe")
    return last.get("api") == "dx11" and ran_exe in (None, s["inject_exe"] or None)


def _ffx_single(st: Dict) -> bool:
    root = st["settings"]["install_path"] or st.get("install_path")
    if not root or not os.path.isdir(root):
        return False
    return bool(report.fg_route(gamefiles.scan(root, versions=False)).get("single"))


def uses(ctx, m: Optional[installer.Manifest] = None) -> Dict[str, List[str]]:
    """The names of who needs each unit (Game Mode first), and of the games whose single-DLL FSR 3.1 needs AMD's
    loader (ffx_needed) or whose replacement needs DirectX 11 (bridge)."""
    m = m or installer.Manifest(ctx.paths.manifest)
    cfg = globalmode.load_config(globalmode.Files(ctx.paths))
    out: Dict[str, List[str]] = {k: [] for k in ("package", "optiscaler", "optipatcher", "ffx", "ffx_needed", "bridge")}
    if cfg["enabled"] or (cfg["driver_saved"] and cfg["driver"]["kind"] in ("stable", "package")):
        out["package"].append("Game Mode")
    enabled = set(games.enabled_games(ctx))
    names = None
    for appid in state.game_ids(ctx.paths):
        st = state.load_game(ctx.paths, appid)
        s = st["settings"]
        name = st.get("name")
        if not name:
            if names is None:
                names = {g["appid"]: g["name"] for g in report.list_games(ctx)}
            name = names.get(appid) or str(appid)
        if appid in enabled:
            out["package"].append(name)
        if s["inject"]:
            out["optiscaler"].append(name)
            if s["optipatcher"]:
                out["optipatcher"].append(name)
            if _bridge_needed(ctx, appid, st, m):
                out["bridge"].append(name)
        if s["fsr_xess"]:
            out["ffx"].append(name)
            if _ffx_single(st):
                out["ffx_needed"].append(name)
    return out


# --- the seven components --------------------------------------------------------------------------------------------

def _igc_version(folder: str) -> str:
    """IGC's and ocloc's versions from their file names (libigc.so.2.10.10+18926, ocloc-25.18.1); "Unknown"
    without."""
    parts = []
    for label, pattern, rx in (("IGC", "igc/**/libigc.so.*", r"libigc\.so\.(\d+\.\d+\.\d+)(?:\+\d+)?$"),
                               ("ocloc", "neo/bin/ocloc-*", r"ocloc-(\d+(?:\.\d+)+)$")):
        found = sorted({m.group(1) for p in glob.glob(os.path.join(folder, pattern), recursive=True)
                        for m in [re.search(rx, p)] if m}, key=lambda v: tuple(int(x) for x in v.split(".")))
        if found:
            parts.append("%s %s" % (label, found[-1]))
    return " · ".join(parts) or "Unknown"


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _fetched(ctx, sizer, cid, base, managed, pkg_present, home, needed=None) -> Dict:
    part = {"igc": "igc", "sdk": "sdk", "ffx": "ffx"}[cid]
    folder = os.path.join(base, package.FETCHED_DIRS[part]) if base else None
    script = managed and base and os.path.isfile(os.path.join(base, installer.SCRIPTS[part]))
    if cid == "ffx" and not needed and not (folder and os.path.isdir(folder)):
        return _component(cid, "optional", detail="Not needed until a game's FSR 3.1 frame generation uses it.")
    if not folder:
        return _component(cid, detail="Comes with xess-xmx-linux.")
    path = _short(folder, home)
    if not os.path.isdir(folder):
        why = "Needed by " + _names(needed) if needed else "Comes with xess-xmx-linux."
        return _component(cid, "missing" if pkg_present and managed else "absent", path=path,
                          detail=_lines("Not downloaded.", why), repair=bool(script))
    missing = package.fetched_missing(base, part)
    if cid == "igc":
        version = _igc_version(folder)
        extra = None
    elif cid == "sdk":
        raw = _read_text(os.path.join(folder, "VERSION"))
        version = raw[1:] if raw and raw[:1] == "v" else raw
        runtime = pe.file_version(os.path.join(folder, "libxess.dll"))
        extra = "XeSS runtime %s" % runtime if runtime else None
        version = version or "Unknown"
    else:
        version = _read_text(os.path.join(folder, "VERSION")) or \
            pe.file_version(os.path.join(folder, "amd_fidelityfx_loader_dx12.dll")) or "Unknown"
        extra = "Needed by " + _names(needed) if needed else None
    if not managed:
        state_ = "external"
    else:
        state_ = "incomplete" if missing else "installed"
    removal = None
    if cid == "ffx" and managed:
        removal = {"unit": "ffx", "blocked": None}
    return _component(cid, state_, version, sizer.measure(folder), path,
                      _lines("Missing: " + ", ".join(missing) if missing else None, extra), repair=bool(script),
                      removal=removal)


def components(ctx, sizer: Sizer, users: Dict[str, List[str]]) -> List[Dict]:
    paths, home = ctx.paths, ctx.home
    own = package.installed_dir(paths)
    present = os.path.isfile(os.path.join(own, "xmx-stock.sh"))
    exists = os.path.isdir(own)
    external = None
    if not exists:
        found = package.find_packages(home)
        external = found[-1] if found else None
    base = own if exists else external
    managed = exists
    release = package.state(base)["version"] if base else None
    outdated = bool(managed and release and release != PACKAGE["version"])
    pkg_blocked = _blocked(users["package"])

    # the nested parts first: the package's own bytes leave them out
    igc = _fetched(ctx, sizer, "igc", base, managed, present, home)
    sdk = _fetched(ctx, sizer, "sdk", base, managed, present, home)
    ffx = _fetched(ctx, sizer, "ffx", base, managed, present, home, users["ffx_needed"])
    if ffx["removal"]:
        ffx["removal"]["blocked"] = _blocked(users["ffx"])

    bridge_file = os.path.join(base, package.BRIDGE_DIR, optiscaler.BRIDGE) if base else None
    if not base:
        bridge = _component("bridge", detail="Comes with xess-xmx-linux.")
    elif os.path.isfile(bridge_file):
        bridge = _component("bridge", "installed" if managed else "external",
                            pe.file_version(bridge_file) or "Bundled · %s" % (release or "Unknown"),
                            sizer.measure(os.path.join(base, package.BRIDGE_DIR)), _short(bridge_file, home),
                            "Shared copy: a game gets its own when its replacement needs DirectX 11.",
                            repair=managed and not outdated,
                            removal={"unit": "package", "blocked": pkg_blocked} if managed else None)
    else:
        # a part of the pinned release (an older one may have none)
        needed = users["bridge"]
        bridge = _component("bridge", "missing" if managed and (needed or not outdated) else "absent",
                            path=_short(bridge_file, home),
                            detail=_lines("Needed by " + _names(needed) if needed else None,
                                          "Update xess-xmx-linux to get it." if outdated else None),
                            repair=managed and present and not outdated)

    if managed:
        st = package.state(own)
        lib = drivers.stable_library(own)
        mesa = driver.mesa_version(lib) if lib and os.path.isfile(lib) else None
        older = [os.path.basename(d)[len("xess-xmx-linux-"):] for d in package.installed(paths)
                 if os.path.realpath(d) != os.path.realpath(own)]
        pkg = _component("package", "incomplete" if st["missing"] else "installed", release or "Unknown",
                         sizer.measure(own, NESTED), _short(own, home),
                         _lines("Update available: %s" % PACKAGE["version"] if outdated else None,
                                "Missing: " + ", ".join(st["missing"]) if st["missing"] else None,
                                "Stable build: Mesa %s" % mesa["version"] if mesa else None,
                                *["Release %s stays until nothing uses it." % o for o in older]),
                         repair=True, removal={"unit": "package", "blocked": pkg_blocked},
                         update=PACKAGE["version"] if outdated else None)
    elif external:
        pkg = _component("package", "external", release, None, _short(external, home),
                         "Unpacked by hand; the plugin doesn't change it.")
    else:
        needed = users["package"]
        pkg = _component("package", "missing" if needed else "absent",
                         detail="Needed by " + _names(needed) if needed else None, repair=True)

    d = optiscaler.tool_dirs(paths)
    opti_dir = d["optiscaler"]
    if os.path.isdir(opti_dir):
        missing = [f for f in OPTISCALER_FILES if not os.path.isfile(os.path.join(opti_dir, f))]
        lx = pe.file_version(os.path.join(opti_dir, "libxess.dll"))
        opti = _component("optiscaler", "incomplete" if missing else "installed", optiscaler.OPTISCALER["version"],
                          sizer.measure(opti_dir), _short(opti_dir, home),
                          _lines("Missing: " + ", ".join(missing) if missing else None,
                                 "Bundled XeSS %s" % lx if lx else None),
                          repair=True, removal={"unit": "optiscaler", "blocked": _blocked(users["optiscaler"])})
    else:
        needed = users["optiscaler"]
        opti = _component("optiscaler", "missing" if needed else "absent",
                          detail="Needed by " + _names(needed) if needed else None, repair=True)

    asi = d["optipatcher"]
    if os.path.isfile(asi):
        try:
            changed = sha256_file(asi) != optiscaler.OPTIPATCHER["sha256"]
            state_ = "incomplete" if changed else "installed"
        except OSError:
            changed, state_ = False, "incomplete"
        patcher = _component("optipatcher", state_, optiscaler.OPTIPATCHER["version"], sizer.measure(asi),
                             _short(asi, home),
                             "OptiPatcher.asi differs from %s." % optiscaler.OPTIPATCHER["version"] if changed else None,
                             repair=True,
                             removal={"unit": "optipatcher", "blocked": _blocked(users["optipatcher"])})
    else:
        needed = users["optipatcher"]
        patcher = _component("optipatcher", "missing" if needed else "absent",
                             detail="Needed by " + _names(needed) if needed else None, repair=True)
    return [pkg, igc, sdk, opti, patcher, bridge, ffx]


# --- shared changes ------------------------------------------------------------------------------------------------

def _file_state(a: Dict) -> str:
    path = a["path"]
    lib = steam.library_of(path)
    if lib and not steam.available(lib):
        return "unreadable"
    if a["kind"] == "mkdir":
        return "present" if os.path.isdir(path) else "missing"
    if not os.path.lexists(path):
        return "missing"
    if a.get("owned") or a.get("sha256") is None:
        return "present" if os.path.isfile(path) else "modified"
    try:
        return "present" if sha256_file(path) == a["sha256"] else "modified"
    except OSError:
        return "unreadable"


def _kind(a: Dict) -> str:
    if a["kind"] == "replace":
        return "replaced"
    if a["kind"] == "create" and a.get("sha256") is None:
        return "generated"
    return "added"


def _backup(a: Dict) -> Optional[str]:
    if a["kind"] == "replace":
        return a.get("backup") or a["path"] + ".stock"
    if a["kind"] == "hook" and a.get("moved_user"):
        return os.path.join(os.path.dirname(a["path"]), "user_settings.user.py")
    return None


def _change(a: Dict, area: str, path: str, shared: bool, backup: Optional[str] = None) -> Dict:
    return {"area": area, "path": path, "kind": _kind(a), "state": _file_state(a), "backup": backup,
            "shared": shared}


def _area(a: Dict) -> str:
    return "prefix" if cleanup._prefix_of(a["path"]) is not None else "proton"


def _plain(area: str, path: str, home: str, kind: str = "added", present: Optional[bool] = None) -> Dict:
    present = os.path.lexists(path) if present is None else present
    return {"area": area, "path": _short(path, home), "kind": kind, "state": "present" if present else "missing",
            "backup": None, "shared": True}


def shared_changes(ctx, m: installer.Manifest) -> List[Dict]:
    paths, home = ctx.paths, ctx.home
    f = globalmode.Files(paths)
    cfg = globalmode.load_config(f)
    out = []
    helpers = [paths.wrapper, f.cli, os.path.join(f.lib, "decky_xess")]
    for p in helpers:
        if os.path.lexists(p):
            out.append(_plain("helper", p, home))
    session_on = cfg["enabled"] or globalmode.driver_only(cfg)
    for p in (f.dropin, f.path_unit, f.service_unit):
        needed = session_on if p == f.dropin else cfg["enabled"]
        if os.path.lexists(p) or needed:
            out.append(_plain("session", p, home))
    for p in [f.session_env, f.status] + sorted(glob.glob(os.path.join(f.run, "intel_icd.*.json"))):
        if os.path.lexists(p):
            out.append(_plain("session", p, home, kind="generated"))
    for a in m.actions:
        if a["scope"].startswith("inject:"):
            continue
        area = _area(a)
        out.append(_change(a, area, _short(a["path"], home), area == "proton" or a["scope"] == globalmode.SCOPE,
                           _short(_backup(a), home)))
    try:
        names = sorted(os.listdir(paths.downloads))
    except OSError:
        names = []
    for n in names:
        p = os.path.join(paths.downloads, n)
        if os.path.isfile(p):
            out.append(_plain("download", p, home))
    return out


def cached_bytes(paths) -> Optional[int]:
    if not os.path.isdir(paths.downloads):
        return 0
    return Sizer().measure(paths.downloads)


# --- one game ------------------------------------------------------------------------------------------------------

def _before(o: Dict, d: Dict) -> Optional[str]:
    """The launch options before the plugin's first edit of this game."""
    ob = o.get("original") if o else None
    db = d.get("original") if d else None
    if ob is not None and db is not None:
        token = d.get("token")
        return db if token and token in ob else ob
    return ob if ob is not None else db


def options_change(ctx, st: Dict, now: Optional[str]) -> Dict:
    o, d = st.get("options") or {}, st.get("driver") or {}
    pending = state.pending_options(st)
    changes = []
    wrapper_owned = bool(o) and o.get("original") is not None
    if wrapper_owned:
        changes.append("XeSS launch helper")
    if d.get("choice"):
        changes.append(games.DRIVER_NAMES.get(d["choice"], d["choice"]))
    before = _before(o, d)
    manual_here = now is not None and (launchopts.has_wrapper(now) or bool(
        set(launchopts.environment(now, ctx.home)) & set(launchopts.DRIVER_VARS)))
    if now is None:
        state_ = "unreadable"
    elif pending:
        state_ = "pending"
    elif not changes:
        state_ = "manual" if manual_here else "unchanged"
        if not o and not d:
            before = now
    else:
        p = launchopts.parse(now)
        words = [w.text for w in p.words[:p.command or 0]] if p.command is not None else [w.text for w in p.words]
        lost = (wrapper_owned and not launchopts.has_wrapper(now)) or (d.get("choice") and d.get("token") and
                                                                       d["token"] not in words)
        state_ = "modified" if lost else "applied"
    return {"before": before, "now": now, "pending": pending["expected"] if pending else None, "state": state_,
            "changes": changes}


def proton_change(ctx, st: Dict, tool: Optional[str]) -> Dict:
    """"" is Steam's default Proton (a real value), None a choice Steam didn't return."""
    def name(t):
        if t is None:
            return None
        return steam.tool_display_name(ctx.steam_root, t) if t and ctx.steam_root else ("" if not t else t)

    compat = st.get("compat")
    now = name(tool)
    if not compat:
        return {"before": now, "now": now, "pending": None, "state": "unreadable" if tool is None else "unchanged",
                "changes": []}
    state_ = "unreadable" if tool is None else "applied" if tool == compat.get("set") else "modified"
    return {"before": name(compat.get("previous") or ""), "now": now, "pending": None, "state": state_,
            "changes": [name(compat.get("set") or "")]}


def _required(ctx, appid: int, st: Dict, m: installer.Manifest) -> List[str]:
    """The game-folder files the replacement needs, relative to its folder."""
    s = st["settings"]
    if not s["inject"] or not s["inject_dir"]:
        return []
    exe = os.path.join(s["inject_dir"], s["inject_exe"]) if s["inject_exe"] else None
    plan = optiscaler.plan_for(exe, appid, s["spoof"]) if exe and os.path.isfile(exe) else None
    need = ["dxgi.dll", "OptiScaler.ini"]
    if _bridge_needed(ctx, appid, st, m, plan):
        need.append(optiscaler.BRIDGE)
    if plan and plan.get("fakenvapi"):
        need += ["fakenvapi.dll", "fakenvapi.ini"]
    if s["optipatcher"]:
        need.append(os.path.join("plugins", "OptiPatcher.asi"))
    return need


def game_inventory(ctx, appid: int, launch_options: Optional[str], compat_tool: Optional[str],
                   m: installer.Manifest) -> Dict:
    home = ctx.home
    st = state.load_game(ctx.paths, appid)
    g = report.installed(ctx, appid)
    root = g["install_path"] if g.get("found") else (st["settings"]["install_path"] or st.get("install_path") or "")
    files = []
    recorded = set()

    def rel(p):
        return os.path.relpath(p, root) if root and (p + "/").startswith(root.rstrip("/") + "/") else _short(p, home)

    for a in m.scoped(optiscaler.scope(appid)):
        recorded.add(a["path"])
        if a["kind"] == "mkdir":
            continue
        c = _change(a, "game", rel(a["path"]), False, rel(_backup(a)) if _backup(a) else None)
        if c["kind"] == "generated" and c["state"] != "present":
            continue   # a log the tool did not write (yet)
        files.append(c)
    folder = st["settings"]["inject_dir"]
    for name in _required(ctx, appid, st, m):
        p = os.path.join(folder, name)
        if p not in recorded:
            files.append({"area": "game", "path": rel(p), "kind": "required",
                          "state": "modified" if os.path.lexists(p) else "missing", "backup": None, "shared": False})
    proton = steam.tool_dir(ctx.steam_root, compat_tool) if compat_tool and ctx.steam_root else \
        ((g.get("proton") or {}).get("dir") if g.get("found") else None) or st.get("proton_dir")
    for a in m.actions:
        if a["scope"].startswith("inject:"):
            continue
        if cleanup._prefix_of(a["path"]) == appid:
            files.append(_change(a, "prefix", _short(a["path"], home), a["scope"] == globalmode.SCOPE,
                                 _short(_backup(a), home)))
        elif proton and (a["path"] + "/").startswith(proton.rstrip("/") + "/"):
            files.append(_change(a, "proton", _short(a["path"], home), True, _short(_backup(a), home)))
    own, _kept = cleanup.game_actions(ctx, m, appid, st)
    blocked = None
    if not own and not os.path.isfile(state.game_path(ctx.paths, appid)):
        blocked = "No changes to remove."
    else:
        try:
            games._check_libraries(ctx, own)
        except WriteRefused as e:
            blocked = "Reconnect the drive first." if "library offline" in str(e) else str(e)
    return {"appid": appid, "files": files, "options": options_change(ctx, st, launch_options),
            "proton": proton_change(ctx, st, compat_tool), "remove_blocked": blocked}


def overview(ctx, appid: Optional[int] = None, launch_options: Optional[str] = None,
             compat_tool: Optional[str] = None) -> Dict:
    """The Inventory of the panel's contract. appid None: the shared part only; launch_options and compat_tool:
    Steam's current values for that game (None: Steam didn't answer)."""
    if appid is not None and (type(appid) is not int or not 0 < appid <= 0xffffffff):
        raise ValueError("Invalid Steam app ID")
    for v in (launch_options, compat_tool):
        if v is not None and not isinstance(v, str):
            raise ValueError("launch options and compatibility tool must be strings")
    m = installer.Manifest(ctx.paths.manifest)
    sizer = Sizer()
    return {"checked_at": time.time(), "components": components(ctx, sizer, uses(ctx, m)),
            "shared": shared_changes(ctx, m), "cached_bytes": cached_bytes(ctx.paths),
            "game": game_inventory(ctx, appid, launch_options, compat_tool, m) if appid is not None else None}


# --- repair and removal -------------------------------------------------------------------------------------------

def repair_component(ctx, cid: str, wrapper_src: str = games.WRAPPER_SRC, runner=None, fetch=None, progress=None,
                     spec: Dict = PACKAGE, tool_specs=None) -> Dict:
    """The named component again, also where setup would keep an existing file: from a verified download or the
    package's own script, staged and checked before it replaces the installed copy, then checked again. A game's own
    copies stay as they are (Repair replacement copies them). The package's Repair is its update when an older
    release is in use, and its setup when it is missing."""
    require_writes(ctx)
    if cid not in COMPONENT_IDS:
        raise ValueError("unknown component: %r" % (cid,))
    paths = ctx.paths
    opti_spec, patcher_spec = tool_specs or (optiscaler.OPTISCALER, optiscaler.OPTIPATCHER)
    if cid == "optiscaler":
        return {"applies": "now", "left": [],
                "affected": [_short(optiscaler.install_optiscaler(paths, fetch, runner or run, opti_spec, progress),
                                    ctx.home)]}
    if cid == "optipatcher":
        return {"applies": "now", "left": [],
                "affected": [_short(optiscaler.install_optipatcher(paths, fetch, patcher_spec, progress), ctx.home)]}
    own = package.installed_dir(paths)
    present = os.path.isfile(os.path.join(own, "xmx-stock.sh"))
    release = package.state(own)["version"] if present else None
    if cid == "package" and (not present or release != spec["version"]):
        res = games.setup_package(ctx, wrapper_src, runner=runner, fetch=fetch, progress=progress, spec=spec)
        left = []
        switch = res.get("switch") or {}
        if switch.get("ok") is False:
            left.append(switch.get("error") or "Game Mode keeps the older release")
        left += ["xess-xmx-linux %s (in use until Game Mode restarts)" % os.path.basename(d)[len("xess-xmx-linux-"):]
                 for d in package.installed(paths) if os.path.realpath(d) != os.path.realpath(res["dir"])]
        cfg = globalmode.load_config(globalmode.Files(paths))
        applies = "restart" if release and (cfg["enabled"] or globalmode.driver_only(cfg)) else "now"
        return {"applies": applies, "left": left, "affected": [_short(res["dir"], ctx.home)]}
    if not present:
        raise WriteRefused("Set up xess-xmx-linux first.")
    if cid == "package":
        done = installer.repair_core(paths, spec, fetch, progress)
    elif cid == "bridge":
        if release != spec["version"]:
            raise WriteRefused("Update xess-xmx-linux first.")
        done = installer.repair_bridge(paths, spec, fetch, progress)
    else:
        done = installer.repair_fetched(own, cid, runner or run, progress)
    return {"applies": "now", "left": [], "affected": done}


@locked
def remove_component(ctx, unit: str) -> Dict:
    """One independently owned unit nothing uses: the package (with its bridge, compiler, SDK and loader), OptiScaler,
    OptiPatcher or AMD's loader, with its cached download."""
    require_writes(ctx)
    if unit not in REMOVAL_UNITS:
        raise ValueError("unknown unit: %r" % (unit,))
    paths = ctx.paths
    users = uses(ctx)
    blocked = _blocked(users[unit])
    if blocked:
        raise WriteRefused(blocked)
    if unit == "package":
        own = package.installed_dir(paths)
        if os.path.isdir(own) and session.in_use(own, ctx.proc):
            raise WriteRefused("A running game uses xess-xmx-linux. Close it first.")
        log = games.remove_package(ctx)["log"]
        return {"applies": "now", "left": [ln for ln in log if ln.startswith("kept ")],
                "affected": [_short(paths.pkg_root, ctx.home)]}
    d = optiscaler.tool_dirs(paths)
    target = {"optiscaler": d["optiscaler"], "optipatcher": os.path.dirname(d["optipatcher"]),
              "ffx": os.path.join(package.installed_dir(paths), "ffx")}[unit]
    if not os.path.lexists(target):
        raise WriteRefused("Not installed.")
    if session.in_use(target, ctx.proc):
        raise WriteRefused("A running game uses it. Close it first.")
    shutil.rmtree(target)
    affected = [_short(target, ctx.home)]
    spec = {"optiscaler": optiscaler.OPTISCALER, "optipatcher": optiscaler.OPTIPATCHER}.get(unit)
    if spec:
        cache = os.path.join(paths.downloads, os.path.basename(spec["url"]))
        if os.path.isfile(cache):
            os.unlink(cache)
            affected.append(_short(cache, ctx.home))
        try:
            os.rmdir(os.path.dirname(target))
        except OSError:
            pass
    return {"applies": "now", "left": [], "affected": affected}


@locked
def repair_proton(ctx, appid: int, launch_options: str, compat_tool: str, running: bool = False) -> Dict:
    """The XMX shim and launch hook again in the game's selected Proton (and the shim in its prefix), where the
    global mode or this game's XMX put them; names the Proton it wrote to."""
    if type(appid) is not int:
        raise ValueError("Invalid Steam app ID")
    if not isinstance(launch_options, str) or not isinstance(compat_tool, str):
        raise WriteRefused("Steam did not answer")
    rep = games._game(ctx, appid, launch_options, bool(running), compat_tool or None)
    pkg = rep["package"]
    if not (pkg["managed"] and pkg["present"]):
        raise WriteRefused("Set up xess-xmx-linux first.")
    st = state.load_game(ctx.paths, appid)
    global_on = globalmode.load_config(globalmode.Files(ctx.paths))["enabled"]
    if not global_on and not st["settings"]["xmx"]:
        raise WriteRefused("Turn on XMX first.")
    pf = rep.get("proton_files")
    name = report.proton_display(ctx, rep, compat_tool or None) or "Proton"
    if not pf:
        raise WriteRefused("%s isn't installed." % checks.proton_name(name) if compat_tool else
                           "Start the game once with Proton first.")
    if pf["hook"] == "other":
        raise WriteRefused("%s runs another xess-xmx-linux's hook; nothing changed." % checks.proton_name(name))
    scope = globalmode.SCOPE if global_on else None
    with games._file_changes(ctx, appid) as m:
        notes = installer.shim_proton(pf["dir"], pkg["dir"], m, scope)
        prefix = rep.get("compatdata")
        if prefix and (rep.get("prefix_files") or {}).get("ready"):
            notes += installer.shim_prefix(prefix, pkg["dir"], m, scope)
        else:
            notes.append("The prefix isn't set up yet: start the game once.")
        if not global_on:
            st.update(proton_dir=pf["dir"], compatdata=prefix or st.get("compatdata"))
            state.save_game(ctx.paths, st)
    return {"applies": "next_launch", "left": notes, "affected": [checks.proton_name(name)]}
