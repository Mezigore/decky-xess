"""Switching things on and off: per game (XeSS on XMX through the launch wrapper, OptiScaler in place of DLSS or
FSR), for every game (the global XMX mode), and the downloads.

Only the frontend can write Steam's launch options (SteamClient.Apps.SetAppLaunchOptions). So a switch that
changes them has two steps: the functions here do the file work, keep what they did in the game's state and
return the new string; the frontend writes it, reads it back and passes that to confirm(). Every write here needs
that the read-only mode (Advanced, off by default) is off."""

import glob
import os
import re
import shutil
from contextlib import contextmanager
from typing import Dict, List, Optional

from . import driver, drivers, gamefiles, globalmode, installer, launchopts, optiscaler, overlay, package, report, \
    session, shims, state, steam
from .sysutil import atomic_write, locked, run, state_lock

PY_MODULES = os.path.dirname(os.path.abspath(__file__))
WRAPPER_SRC = os.path.join(os.path.dirname(os.path.dirname(PY_MODULES)), "bin", "decky-xess-run")


class WriteRefused(RuntimeError):
    pass


def require_writes(ctx: report.Context) -> None:
    if state.load_plugin_settings(ctx.paths)["read_only"]:
        raise WriteRefused("read-only mode is on (Advanced): the plugin changes nothing")


def _refresh_confs(ctx, configs, pkg=None):
    """pkg: the package every file names from now on (an update), else the one each names."""
    installs = None
    changed = 0
    for appid, conf in configs.items():
        st = state.load_game(ctx.paths, appid)
        s = st["settings"]
        if (s["inject"] or s["fsr_xess"]) and not s["install_path"]:
            # Before the launch-time scan, even the saved settings had only the executable folder.
            if installs is None:
                games = steam.scan_games(ctx.steam_root) if ctx.steam_root else []
                installs = {g["appid"]: g["install_path"] for g in games}
            s["install_path"] = installs.get(appid, "")
        # A pending removal must still allow the game to start without XMX.
        required = (st.get("options") or {}).get("removing") is None
        if "REQUIRE_XMX" in conf:
            required = conf["REQUIRE_XMX"] == "1"
        changed += state.write_conf(ctx.paths, appid, s, pkg or conf.get("PKG") or _pkg_dir(ctx), require_xmx=required)
    return changed


def _game_confs(paths):
    return {i: state.read_conf(state.conf_path(paths, i)) for i in state.game_ids(paths)
            if os.path.isfile(state.conf_path(paths, i)) and os.path.isfile(state.game_path(paths, i))}


def refresh_runtime(ctx: report.Context, runner=run) -> Dict:
    """Bring installed launch helpers up to date without enabling anything or changing Steam settings."""
    paths = ctx.paths
    f = globalmode.Files(paths)
    changed = {"cli_and_lib": False, "wrapper": False, "units": 0, "hooks": 0, "confs": 0, "pruned": []}
    if not os.path.isdir(paths.base):
        return changed
    if state.load_plugin_settings(paths)["read_only"]:
        return {"skipped": "read-only mode"}
    try:
        with state_lock(paths):
            if state.load_plugin_settings(paths)["read_only"]:
                return {"skipped": "read-only mode"}
            configs = _game_confs(paths)
            wrapper = os.path.isfile(paths.wrapper)
            # Older per-game installs could have injection without a CLI. Upgrade that runtime as a pair:
            # the new wrapper must never be published before its anti-cheat command is available.
            needs_cli = wrapper and any(c.get("INJECT") == "1" or c.get("FSR") == "xess" for c in configs.values())
            if needs_cli or os.path.isfile(f.cli) or os.path.isdir(os.path.join(f.lib, "decky_xess")):
                changed["cli_and_lib"] = globalmode.install_cli(f, PY_MODULES)
            if wrapper:
                changed["wrapper"] = installer.install_wrapper(WRAPPER_SRC, paths)
            cfg = globalmode.load_config(f)
            if (cfg["enabled"] or globalmode.driver_only(cfg)) and ctx.steam_root:
                changed["units"] = globalmode.install_units(f, ctx.steam_root, existing_only=True)
            if cfg["enabled"]:
                m = installer.Manifest(paths.manifest)
                changed["hooks"] = sum(installer.refresh_hook(a, cfg["pkg"] or _pkg_dir(ctx), m)
                                       for a in m.actions if a["kind"] == "hook")
            changed["confs"] = _refresh_confs(ctx, configs)
            drivers.write_stable_icd(paths, paths.pkg_dir())
            changed["pruned"] = prune_packages(ctx)
    finally:
        # A later hook or config failure must not leave already updated units waiting for another change.
        if changed["units"]:
            rc, _ = globalmode.systemctl(runner, "daemon-reload")
            if rc:
                raise RuntimeError("systemctl --user daemon-reload failed")
    return changed


def _intel_first64(icds: List[Dict]) -> List[str]:
    intel = [i for i in icds if i["kind"] == "intel"]
    return [i["json"] for i in intel if str(i["arch"]) == "64"] + [i["json"] for i in intel if str(i["arch"]) != "64"]


def _game(ctx: report.Context, appid: int, launch_options: str, running: bool,
          compat_tool: Optional[str] = None, choice: Optional[Dict] = None) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    rep = report.game_report(ctx, appid, launch_options, False, compat_tool, choice, fresh=True)
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    return rep


def _wrapper_on(ctx: report.Context, st: Dict, launch_options: str, rep: Dict, add_stock_icd: bool) -> Dict:
    """The wrapper in the launch options (pending until confirm()); nothing to write when it is there already."""
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    st.update(name=rep["name"], install_path=rep["install_path"])
    stock_icd = None
    env = launchopts.environment(launch_options, ctx.home)
    var = next((v for v in launchopts.DRIVER_VARS if env.get(v)), None)
    if add_stock_icd and var:
        # An explicit driver list wins over the session. Overlay and retry need no other diagnostics.
        info = rep["driver"]["icd_info"] if "driver" in rep else [
            driver.read_icd(p, ctx.lib_dirs) for p in driver.driver_list(launch_options, {}, ctx.home)["icds"]]
        intel = _intel_first64(info)
        if intel and [p for p in env[var].split(":") if p] != intel:
            stock_icd = ":".join(intel)
    try:
        edit = launchopts.apply(launch_options, ctx.paths.wrapper, stock_icd, add_stock_icd)
    except launchopts.EditError as e:
        raise WriteRefused(str(e))
    if edit.changed:
        st["options"] = {"original": launch_options, "applied": None, "pending": edit.options,
                         "added": edit.added, "had_command": edit.had_command, "removing": None}
    elif not st.get("options"):
        # the wrapper was there already (put in by hand): undo can only take the plugin's words out
        st["options"] = {"original": None, "applied": launch_options, "pending": None, "added": None,
                          "had_command": True, "removing": None}
    else:
        if st["options"].get("applied") is None:
            st["options"]["applied"] = st["options"].get("pending") or launch_options
        st["options"].update(pending=None, removing=None)
    return {"options": edit.options, "changed": edit.changed}


def _restore(o: Dict, launch_options: str) -> str:
    try:
        return launchopts.restore(launch_options, o.get("applied") or o.get("pending"), o.get("original"),
                                  o.get("added"), o.get("had_command", True))
    except launchopts.EditError as e:
        raise WriteRefused(str(e))


def _wrapper_off(st: Dict, launch_options: str) -> Dict:
    o = st.get("options") or {}
    new = _restore(o, launch_options)
    o.update(pending=None, removing=new)
    # No write: the fresh read from Steam already confirms removal.
    st["options"] = o if new != launch_options else None
    return {"options": new, "changed": new != launch_options}


def _off_edit(st: Dict, s: Dict, current: str) -> Dict:
    if any(s[k] for k in ("xmx", "inject", "fg", "fsr_xess", "overlay")):
        return {"options": current, "changed": False}
    return _wrapper_off(st, current)


def _save_switch(ctx, st, s):
    st["settings"] = s
    if st["options"]:
        state.write_conf(ctx.paths, st["appid"], s, _pkg_dir(ctx), require_xmx=st["options"].get("removing") is None)
    state.save_game(ctx.paths, st)
    if not st["options"]:
        state.remove_game(ctx.paths, st["appid"])


@contextmanager
def _file_changes(ctx, appid):
    """A failed setup must not undo an earlier setup, including a shared Proton or a repaired file."""
    m = installer.Manifest(ctx.paths.manifest)
    before = {(a["path"], a["kind"]) for a in m.actions}
    conf = state.conf_path(ctx.paths, appid)
    try:
        with open(conf, "rb") as f:
            previous = f.read()
    except FileNotFoundError:
        previous = None
    try:
        yield m
    except Exception as e:
        try:
            installer.undo(m, match=lambda a: (a["path"], a["kind"]) not in before, rollback=True)
            if previous is None:
                state.remove_game(ctx.paths, appid)
            elif os.path.isfile(conf):
                with open(conf, "rb") as f:
                    if f.read() != previous:
                        atomic_write(conf, previous, 0o600)
        except Exception as undo_error:
            raise WriteRefused("Setup failed: %s; rollback incomplete: %s" % (e, undo_error)) from e
        raise WriteRefused("Setup failed: %s" % e) from e


def _pkg_dir(ctx: report.Context) -> str:
    return package.installed_dir(ctx.paths)


def _global_enabled(ctx: report.Context) -> bool:
    """Frame generation alone keeps the wrapper only with the global mode: without it there is no XMX."""
    return bool(globalmode.load_config(globalmode.Files(ctx.paths))["enabled"])


def _write_conf(ctx: report.Context, appid: int, s: Dict) -> None:
    state.write_conf(ctx.paths, appid, s, _pkg_dir(ctx), require_xmx=True)


def _check_anticheat(rep: Dict, action: str) -> None:
    if rep["files"]["anticheat"]:
        raise WriteRefused("anti-cheat found (%s): no %s in this game"
                           % (", ".join(a["name"] for a in rep["files"]["anticheat"]), action))


def _check_fg(s: Dict) -> None:
    if s["fg"] and s["inject"]:
        raise WriteRefused("switch off XeSS in place of DLSS/FSR before choosing frame generation")


# --- the upscaler line in the game's corner ------------------------------------------------------------------------

@locked
def set_overlay(ctx: report.Context, appid: int, launch_options: str, on: bool, wrapper_src: str) -> Dict:
    """The upscaler line for one game, from its next start: the launch wrapper starts MangoHud with the plugin's
    config and the updater. Switching it off takes the wrapper out again when nothing else needs it."""
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
    s = state.check_settings(dict(st["settings"], overlay=bool(on)))
    if on:
        rep = report.installed(ctx, appid)
        res = _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=bool(s["xmx"]))
    else:
        res = _off_edit(st, s, launch_options)
    with _file_changes(ctx, appid):
        if on:
            installer.install_wrapper(wrapper_src, ctx.paths)
            globalmode.install_cli(globalmode.Files(ctx.paths), PY_MODULES)
            overlay.install(ctx.paths, appid)
        _save_switch(ctx, st, s)
    return res


# --- frame generation ------------------------------------------------------------------------------------------------

def set_frame_generation(ctx: report.Context, appid: int, launch_options: str, fg: int, wrapper_src: str,
                         runner=None, progress=None) -> Dict:
    """The frame generation multiplier for one game (XESS_FG), from its next start. In a game whose frame generation
    is FSR 3.1's, XeSS-FG takes its place (FSR=xess; not with OptiScaler in the game). The launch wrapper goes in
    when nothing else put it there, and out again with 0 when nothing else needs it."""
    notes = []
    rep = _fg_game(ctx, appid) if fg else {}
    if (rep.get("fg") or {}).get("single"):
        st = state.load_game(ctx.paths, appid)
        _plan_fg(ctx, st, launch_options, fg, rep)
        try:
            notes = installer.fetch_ffx(_pkg_dir(ctx), progress=progress, **({"runner": runner} if runner else {}))
        except installer.SetupError as e:
            raise WriteRefused(str(e))
        if notes:
            rep = _fg_game(ctx, appid)
    # A download can take minutes. Merge with the latest settings after it finishes.
    return _apply_fg(ctx, appid, launch_options, fg, wrapper_src, rep, notes)


def _fg_game(ctx, appid):
    rep = report.installed(ctx, appid)
    if rep["found"]:
        rep["files"] = gamefiles.scan(rep["install_path"], versions=False)
        rep["fg"] = report.fg_route(rep["files"])
    return rep


def _plan_fg(ctx, st, launch_options, fg, rep):
    require_writes(ctx)
    s = state.check_settings(dict(st["settings"], fg=fg))
    _check_fg(s)
    if s["fg"] and not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    route = rep.get("fg") or {}
    if s["fg"] and not route["route"]:
        raise WriteRefused(route["text"])
    if s["fg"] and route["route"] == "fsr":
        _check_anticheat(rep, "FSR replacement")
    why = xmx_available(ctx, st) if s["fg"] else None
    if why:
        raise WriteRefused(why)
    s["fsr_xess"] = bool(s["fg"] and route["route"] == "fsr")
    if s["fg"]:
        res = _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=bool(s["xmx"]))
    else:
        res = _off_edit(st, s, launch_options)
    return s, res


@locked
def _apply_fg(ctx, appid, launch_options, fg, wrapper_src, rep, notes):
    st = state.load_game(ctx.paths, appid)
    s, res = _plan_fg(ctx, st, launch_options, fg, rep)
    with _file_changes(ctx, appid):
        if s["fg"]:
            if s["fsr_xess"]:
                s["install_path"] = rep["install_path"]
                globalmode.install_cli(globalmode.Files(ctx.paths), PY_MODULES)
            installer.install_wrapper(wrapper_src, ctx.paths)
        _save_switch(ctx, st, s)
    return dict(res, notes=notes)


# --- XeSS on XMX for one game (xmx-stock.sh), when the global mode is not used ----------------------------------

@locked
def enable(ctx: report.Context, appid: int, launch_options: str, settings: Dict, wrapper_src: str,
           running: bool = False, compat_tool: Optional[str] = None) -> Dict:
    rep = _game(ctx, appid, launch_options, running, compat_tool or settings.get("compat_tool"))
    if rep["support"]["ok"] is not True:
        raise WriteRefused("XeSS on XMX is not available: " + rep["support"]["reason"])
    pkg = rep["package"]
    if not (pkg["managed"] and pkg["ready"]):
        raise WriteRefused("set up xess-xmx-linux in the plugin first")
    st = state.load_game(ctx.paths, appid)
    merged = dict(st["settings"])
    merged.update(settings)
    merged["xmx"] = True
    s = state.check_settings(merged)
    _check_fg(s)
    if s["inject"] or s["fsr_xess"]:
        _check_anticheat(rep, "DLL injection or FSR replacement")
    if s["xess_latest"] and not rep["xess_latest"]["allowed"]:
        raise WriteRefused("no newer XeSS for this game: " + rep["xess_latest"]["reason"])
    proton_dir = (rep.get("proton_files") or {}).get("dir")
    if rep.get("compat_tool") and not proton_dir:
        raise WriteRefused("the selected Proton (%s) is not installed" % rep["compat_tool"])
    if not proton_dir or not os.path.isdir(proton_dir) or not rep.get("compatdata"):
        raise WriteRefused("start the game once with Proton first")
    res = _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=True)
    st.update(proton_dir=proton_dir, compatdata=rep["compatdata"])
    with _file_changes(ctx, appid) as m:
        if s["inject"] or s["fsr_xess"]:
            s["install_path"] = rep["install_path"]
        globalmode.install_cli(globalmode.Files(ctx.paths), PY_MODULES)
        installer.install_wrapper(wrapper_src, ctx.paths)
        notes = installer.shim_proton(proton_dir, pkg["dir"], m)
        notes += installer.shim_prefix(rep["compatdata"], pkg["dir"], m)
        _save_switch(ctx, st, s)
    return dict(res, notes=notes)


@locked
def disable(ctx: report.Context, appid: int, launch_options: str, running: bool = False) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    _check_dependents(ctx, "xmx:%d" % appid)
    st = state.load_game(ctx.paths, appid)
    st["settings"]["xmx"] = False
    res = _off_edit(st, st["settings"], launch_options)
    _save_switch(ctx, st, st["settings"])
    return res


@locked
def confirm(ctx: report.Context, appid: int, read_back: str) -> Dict:
    """What the frontend read back after writing: the switch is done when it is the string prepared."""
    require_writes(ctx)
    if read_back is None:
        raise WriteRefused("Steam did not answer")
    st = state.load_game(ctx.paths, appid)
    o = st.get("options") or {}
    if o.get("pending") is None and o.get("removing") is None and st.get("driver"):
        return _confirm_driver(ctx, st, read_back)
    expected = o.get("pending") if o.get("pending") is not None else o.get("removing")
    ok = expected is not None and read_back == expected
    if ok and o.get("pending") is not None:
        o.update(applied=o["pending"], pending=None)
        st["options"] = o
    elif ok:
        st["options"] = None
        state.remove_game(ctx.paths, appid)
    if ok:
        state.save_game(ctx.paths, st)
    return {"ok": ok, "expected": expected, "read_back": read_back}


@locked
def retry_pending(ctx: report.Context, appid: int, current_options: str) -> Dict:
    """Retry against Steam's fresh value, preserving edits made since the first attempt."""
    require_writes(ctx)
    if current_options is None:
        raise WriteRefused("Steam did not answer")
    st = state.load_game(ctx.paths, appid)
    pending = state.pending_options(st)
    if not pending:
        raise WriteRefused("no pending launch options")
    if pending["owner"] == "driver":
        return _retry_driver(ctx, st, current_options)
    if current_options == pending["expected"]:
        if pending["kind"] == "off":
            st["options"] = None
        else:
            st["options"].update(pending=None, applied=current_options)
        res = {"changed": False, "options": current_options}
    elif pending["kind"] == "off":
        res = _wrapper_off(st, current_options)
    else:
        rep = report.installed(ctx, appid)
        res = _wrapper_on(ctx, st, current_options, rep, bool(st["settings"]["xmx"]))
    state.save_game(ctx.paths, st)
    if st["options"] is None:
        state.remove_game(ctx.paths, appid)
    return res


@locked
def update_settings(ctx: report.Context, appid: int, settings: Dict, launch_options: str) -> Dict:
    """Frame generation and the newer XeSS: only the wrapper's file changes."""
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
    s = state.check_settings(dict(st["settings"], fg=settings.get("fg", st["settings"]["fg"]),
                                  xess_latest=settings.get("xess_latest", st["settings"]["xess_latest"])))
    _check_fg(s)
    if s["xess_latest"]:
        g = report.installed(ctx, appid)
        latest = report.xess_latest_check(gamefiles.scan(g["install_path"])) if g["found"] else {}
        if not latest.get("allowed"):
            raise WriteRefused("no newer XeSS for this game: " + latest.get("reason", ""))
    st["settings"] = s
    if os.path.isfile(state.conf_path(ctx.paths, appid)):
        _write_conf(ctx, appid, s)
    state.save_game(ctx.paths, st)
    return s


# --- XeSS in place of DLSS or FSR: OptiScaler ---------------------------------------------------------------------

def xmx_available(ctx: report.Context, st: Dict) -> Optional[str]:
    """None when this game's XeSS will have XMX (global mode on and checked, or XMX per game); else why not."""
    f = globalmode.Files(ctx.paths)
    cfg = globalmode.load_config(f)
    if cfg["enabled"]:
        chk = globalmode.read_status(f) or {}
        return None if chk.get("ok") else "the global XMX mode failed its check: %s" % chk.get("reason")
    if st["settings"].get("xmx"):
        return None
    return "XMX is not on: switch on \"XMX for every game\" (or XMX for this game) first"


def _plan_inject(ctx, appid, launch_options, opts, running=False):
    rep = _game(ctx, appid, launch_options, running, opts.get("compat_tool"), opts)
    _check_anticheat(rep, "DLL injection")
    st = state.load_game(ctx.paths, appid)
    if st["settings"]["fg"]:
        raise WriteRefused("switch off the frame generation override before enabling XeSS in place of DLSS/FSR")
    why = xmx_available(ctx, st)
    if why:
        raise WriteRefused(why)
    if rep["support"]["ok"] is not True:
        raise WriteRefused("XeSS on XMX is not available with this game's driver: " + rep["support"]["reason"])
    if rep.get("proton_hides_intel"):
        raise WriteRefused(report.PROTON_HIDES)
    inj = rep["injection"]
    c = inj["selected"]
    if not c:
        raise WriteRefused("The game executable changed. Choose it again in Advanced.")
    if not rep["has_dlss_fsr"]:
        raise WriteRefused("No DLSS or FSR upscaler found for this game.")
    if any(n.lower() == optiscaler.BRIDGE for n in inj["other"]):
        raise WriteRefused("The game folder has its own %s: XeSS on DirectX 11 needs that name for its bridge."
                           % optiscaler.BRIDGE)
    if inj["other"]:
        raise WriteRefused("Another tool is already in the game folder: " + ", ".join(inj["other"]))
    plan = inj["plan"]
    old = st["settings"]
    same = old["inject"] and c["exe"] == old["inject_exe"] and os.path.realpath(
        os.path.join(rep["install_path"], c["dir"])) == old["inject_dir"]
    if opts.get("spoof") is not None:
        plan["spoof"] = bool(opts["spoof"])
    elif same:
        plan["spoof"] = old["spoof"]
    patcher = bool(opts.get("optipatcher", old["optipatcher"] if old["inject"] else inj["optipatcher_listed"]))
    bridge = os.path.join(_pkg_dir(ctx), "dx11bridge", "libxess_dx11.dll")
    if plan["dx11"] and not os.path.isfile(bridge):
        raise WriteRefused("DirectX 11 support is missing. Set up xess-xmx-linux in Advanced.")
    s = state.check_settings(dict(old, inject=True, inject_exe=c["exe"], optipatcher=patcher,
                                  install_path=rep["install_path"], spoof=plan["spoof"], fsr_xess=False))
    return st, s, rep


def _install_injection(ctx, rep, s, m, previous_exe=None):
    inj = rep["injection"]
    bridge = os.path.join(_pkg_dir(ctx), "dx11bridge", "libxess_dx11.dll")
    res = optiscaler.inject(ctx.paths, rep["appid"], rep["install_path"], inj["selected"]["dir"],
                            rep["files"]["anticheat"], s["optipatcher"], m, inj["plan"], bridge, previous_exe)
    s["inject_dir"] = res["dir"]
    return res


@locked
def check_inject(ctx, appid, launch_options, opts):
    """Check the same selection, conflicts and Steam edit before fetching tools. Recheck after the download."""
    st, _, rep = _plan_inject(ctx, appid, launch_options, opts)
    if rep["global"]["restart_needed"]:
        raise WriteRefused("Restart Game Mode first.")
    if not rep["proton_files"] or not (rep["prefix_files"] or {}).get("ready"):
        raise WriteRefused("Start the game once with Proton first.")
    if rep["proton_files"]["igdext"] != "shim":
        raise WriteRefused("Proton needs XMX setup again. See Advanced → Details.")
    if state.pending_options(st):
        raise WriteRefused("Launch options not confirmed. Retry first.")
    _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=bool(st["settings"]["xmx"]))
    return {"ok": True}


@locked
def enable_inject(ctx: report.Context, appid: int, launch_options: str, opts: Dict, wrapper_src: str,
                  running: bool = False) -> Dict:
    st, s, rep = _plan_inject(ctx, appid, launch_options, opts, running)
    if st["settings"]["inject"]:
        raise WriteRefused("Already on. Change the game settings in Advanced.")
    out = _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=bool(st["settings"]["xmx"]))
    with _file_changes(ctx, appid) as m:
        globalmode.install_cli(globalmode.Files(ctx.paths), PY_MODULES)
        res = _install_injection(ctx, rep, s, m)
        installer.install_wrapper(wrapper_src, ctx.paths)
        _save_switch(ctx, st, s)
    return dict(out, notes=["OptiScaler %s in %s: %s" % (optiscaler.OPTISCALER["version"], res["dir"],
                                                         ", ".join(res["files"]))])


@locked
def reconfigure_inject(ctx: report.Context, appid: int, opts: Dict) -> Dict:
    """Change only OptiScaler and its settings. Steam's launch options and Proton choice stay in place."""
    st, s, rep = _plan_inject(ctx, appid, opts.get("launch_options", ""), opts, opts.get("running"))
    old = st["settings"]
    if not old["inject"] or state.pending_options(st):
        raise WriteRefused("Finish switching on XeSS in place of DLSS/FSR first.")
    with _file_changes(ctx, appid) as m:
        _check_libraries(ctx, m.scoped(optiscaler.scope(appid)))
        if optiscaler.injected_dir(m, appid) != old["inject_dir"]:
            raise WriteRefused("OptiScaler's folder changed. Check the game files first.")
        with optiscaler.editing(m, appid, old["inject_dir"]):
            _install_injection(ctx, rep, s, m, old["inject_exe"])
            optiscaler.prune(m, appid, s["inject_dir"], rep["injection"]["plan"], s["optipatcher"])
            _save_switch(ctx, st, s)
    return {"ok": True}


@locked
def remember_compat(ctx: report.Context, appid: int, previous: str, current: str) -> Dict:
    """The compatibility tool the game had before the plugin set another (Steam's internal names; "" is Steam's
    default). Kept until the injection is switched off, when the frontend puts it back."""
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
    game = steam.find_game(ctx.steam_root, appid) if ctx.steam_root else None
    if game:
        st.update(name=game["name"], install_path=game["install_path"])
    if not st.get("compat"):
        st["compat"] = {"previous": previous or "", "set": current}
    else:
        st["compat"]["set"] = current
    state.save_game(ctx.paths, st)
    return st["compat"]


@locked
def forget_compat(ctx: report.Context, appid: int) -> Dict:
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
    st["compat"] = None
    state.save_game(ctx.paths, st)
    return {"ok": True}


@locked
def disable_inject(ctx: report.Context, appid: int, launch_options: str, running: bool = False,
                   current_tool: Optional[str] = None) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    st = state.load_game(ctx.paths, appid)
    compat = st.get("compat")
    st["settings"].update(inject=False, inject_dir="", inject_exe="", optipatcher=False, spoof=False)
    res = _off_edit(st, st["settings"], launch_options)
    manifest = installer.Manifest(ctx.paths.manifest)
    _check_libraries(ctx, manifest.scoped(optiscaler.scope(appid)))
    log = optiscaler.uninject(manifest, appid)
    restore = {"compat_restore": compat["previous"]} if compat and current_tool == compat["set"] else {}
    _save_switch(ctx, st, st["settings"])
    return dict(res, notes=log, **restore)


def setup_tools(ctx: report.Context, **kw) -> Dict:
    require_writes(ctx)
    return optiscaler.fetch_tools(ctx.paths, **kw)


# --- XMX for every game: the global mode ---------------------------------------------------------------------------

def _names(ctx):
    return {g["appid"]: g["name"] for g in report.list_games(ctx)}


def dependents(ctx: report.Context, what: str) -> List[Dict]:
    """Only games that would lose their last XMX source need their overrides switched off first."""
    if what == "global":
        ids = state.game_ids(ctx.paths)
    elif re.fullmatch(r"xmx:\d+", what):
        ids = [] if _global_enabled(ctx) else [int(what[4:])]
    else:
        raise WriteRefused("expected global or xmx:<appid>")
    out = []
    names = None
    for appid in ids:
        st = state.load_game(ctx.paths, appid)
        s = st["settings"]
        needs = [key for key in ("inject", "fg", "fsr_xess") if s[key]]
        if not needs or bool(s["xmx"]) == (what == "global"):
            continue
        if names is None:
            names = _names(ctx)
        out.append({"appid": appid, "name": names.get(appid) or st.get("name") or str(appid), "needs": needs})
    return out


def _check_dependents(ctx, what):
    require_writes(ctx)
    games = dependents(ctx, what)
    if games:
        raise WriteRefused("Switch off injection or frame generation first: " + ", ".join(g["name"] for g in games))


def global_enable(ctx: report.Context, choice, runner=None) -> Dict:
    """choice: a driver ID (system, stable, main) saved as the default, an earlier panel's {"kind", "icd"}, or
    {} to keep the saved default."""
    require_writes(ctx)
    pkg = _pkg_dir(ctx)
    if not report.package.state(pkg)["ready"]:
        raise WriteRefused("set up xess-xmx-linux in the plugin first")
    if not ctx.steam_root:
        raise WriteRefused("Steam folder not found")
    if isinstance(choice, str):
        choice = dict(_resolve_driver(ctx, choice), saved=True)
    elif not isinstance(choice, dict):
        raise ValueError("expected a driver ID")
    kw = {"runner": runner} if runner else {}
    try:
        return globalmode.enable(globalmode.Files(ctx.paths), ctx.steam_root, pkg, choice, PY_MODULES,
                                 system_icd=ctx.system_icd, sys_drm=ctx.sys_drm, **kw)
    except installer.SetupError as e:
        raise WriteRefused(str(e))


def global_disable(ctx: report.Context, runner=None) -> Dict:
    require_writes(ctx)
    kw = {"runner": runner} if runner else {}
    return globalmode.disable(globalmode.Files(ctx.paths), ctx.steam_root,
                              before_off=lambda: _check_dependents(ctx, "global"), **kw)


def global_status(ctx: report.Context) -> Dict:
    f = globalmode.Files(ctx.paths)
    st = globalmode.status(f, session.steam_environ(ctx.proc))
    pkg = _pkg_dir(ctx)
    st["package"] = report.package.state(pkg)
    st["package"].update(pinned=package.PACKAGE["version"],
                         outdated=bool(st["package"]["present"] and st["package"]["version"] != package.PACKAGE["version"]))
    st["choices"] = globalmode.driver_choices(ctx.home, pkg if st["package"]["present"] else None, ctx.system_icd)
    st["defaults"] = _defaults(ctx, drivers.candidates(ctx, pkg))
    st["tools"] = optiscaler.tools_state(ctx.paths)
    return st


def restart_game_mode(ctx: report.Context, runner=None) -> Dict:
    require_writes(ctx)
    rc, out = globalmode.restart_game_mode(**({"runner": runner} if runner else {}))
    if rc:
        return {"ok": False, "error": "Game Mode restart failed (exit %d): %s" % (rc, out.strip()[-300:])}
    return {"ok": True, "out": out.strip()[-300:]}


def enabled_games(ctx: report.Context) -> List[int]:
    """Games that need the package: the launch wrapper's, or the package's stable driver chosen for them."""
    out = []
    for appid in state.game_ids(ctx.paths):
        st = state.load_game(ctx.paths, appid)
        if _needs_wrapper(ctx, st) or (st.get("driver") or {}).get("choice") == "stable":
            out.append(appid)
    return out


def _needs_wrapper(ctx, st):
    return bool(st.get("options") or os.path.isfile(state.conf_path(ctx.paths, st["appid"])) or
                any(st["settings"][k] for k in ("xmx", "inject", "overlay", "fg", "fsr_xess")))


def _needs_options(ctx, st):
    """Steam's launch options hold something of the plugin's: the wrapper or a driver choice."""
    return bool(_needs_wrapper(ctx, st) or st.get("driver"))


def setup_package(ctx: report.Context, wrapper_src: str, runner=None, **kw) -> Dict:
    """The pinned release, also over an older one: unpacked into a folder of its own, then everything that names the
    older one moves to it (switch_package); the older one goes once nothing uses it (prune_packages)."""
    require_writes(ctx)
    if runner:
        kw["runner"] = runner
    res = installer.setup_package(ctx.paths, wrapper_src, **kw)
    res["switch"] = switch_package(ctx, res["dir"], runner or run)
    with state_lock(ctx.paths):
        res["pruned"] = prune_packages(ctx)
    return res


def switch_package(ctx: report.Context, new: str, runner=run) -> Dict:
    """Global mode, shims and hooks in Steam's folders, and the launch wrapper's files to the package new. With XMX on
    (or a default driver of the package's) the session's check must pass with it first; else nothing moves."""
    f = globalmode.Files(ctx.paths)
    real = os.path.realpath(new)
    with state_lock(ctx.paths):
        drivers.write_stable_icd(ctx.paths, new)
        cfg = globalmode.load_config(f)
    target = dict(cfg)
    notes = []
    if cfg["pkg"] and os.path.realpath(cfg["pkg"]) != real:
        target["pkg"] = new
    kind, build = cfg["driver"]["kind"], cfg["driver"].get("icd")
    if kind == "package" and not os.path.isfile(os.path.join(new, "lib", "mesa-%s" % build, "libvulkan_intel.so")):
        # perf and the older stock builds are gone from the package: its stable build replaces them, as the
        # package's own install.sh does
        target["driver"] = {"kind": "stable", "icd": None}
        notes.append("default driver: xess-xmx-linux's %s is not in %s; its stable build %s replaces it"
                     % (build, os.path.basename(new), package.PACKAGE["stable"]))
    if target != cfg:
        ok, reason = True, ""
        if cfg["enabled"]:
            ok, reason, _v = globalmode.check(f, target, ctx.system_icd, ctx.sys_drm, runner)
        elif globalmode.driver_only(target):
            ok, reason, _v = globalmode.check_driver(f, target, ctx.system_icd, runner)
        if not ok:
            return {"ok": False, "kept": cfg["pkg"], "notes": notes,
                    "error": "Game Mode keeps %s: %s" % (os.path.basename(cfg["pkg"] or "?"), reason)}
    with state_lock(ctx.paths):
        if globalmode.load_config(f) != cfg:
            raise WriteRefused("The XMX settings changed meanwhile; set up xess-xmx-linux again")
        olds = [d for d in package.installed(ctx.paths) if os.path.realpath(d) != real]
        notes += installer.move_to_package(installer.Manifest(ctx.paths.manifest), olds, new)
        moved = _refresh_confs(ctx, {i: c for i, c in _game_confs(ctx.paths).items()
                                     if c.get("PKG") and os.path.realpath(c["PKG"]) != real}, new)
        if moved:
            notes.append("launch wrapper settings of %d games moved to %s" % (moved, os.path.basename(new)))
        if target != cfg:
            globalmode.save_config(f, target)
            if target["enabled"] or globalmode.driver_only(target):
                globalmode._run_check(f, ctx.system_icd, ctx.sys_drm, runner)
    return {"ok": True, "to": new, "notes": notes}


def prune_packages(ctx: report.Context) -> List[str]:
    """Older releases nothing names or runs any more, and their downloads, once the pinned one is in use. A
    release still in Steam's environment or open in a game (also through the stable driver's ICD) stays."""
    paths = ctx.paths
    current = os.path.realpath(_pkg_dir(ctx))
    if current != os.path.realpath(paths.pkg_dir()):
        return []
    f = globalmode.Files(paths)
    refs = {current}
    cfg = globalmode.load_config(f)
    if cfg["pkg"]:
        refs.add(os.path.realpath(cfg["pkg"]))
    refs.update(os.path.realpath(c["PKG"]) for c in _game_confs(paths).values() if c.get("PKG"))
    for a in installer.Manifest(paths.manifest).actions:
        if a["kind"] == "hook":
            owner = shims.hook_package(a["path"])
            if owner:
                refs.add(os.path.realpath(owner))
    log = []
    for d in package.installed(paths):
        if os.path.realpath(d) in refs or session.in_use(d, ctx.proc):
            continue
        shutil.rmtree(d)
        log.append("removed " + d)
        for icd in glob.glob(os.path.join(f.run, "intel_icd.*.json")):
            lib = driver.read_icd(icd)["library"] or ""
            if os.path.realpath(lib).startswith(os.path.realpath(d) + os.sep):
                os.unlink(icd)
                log.append("removed " + icd)
    if not package.installed(paths)[:-1]:
        keep = os.path.basename(package.PACKAGE["url"])
        for p in glob.glob(os.path.join(paths.downloads, "xess-xmx-linux-*.zip*")):
            if os.path.basename(p) != keep:
                os.unlink(p)
                log.append("removed " + p)
    return log


@locked
def remove_package(ctx: report.Context) -> Dict:
    require_writes(ctx)
    busy = enabled_games(ctx)
    if busy:
        raise WriteRefused("switch the plugin off in these games first: %s" % ", ".join(map(str, busy)))
    cfg = globalmode.load_config(globalmode.Files(ctx.paths))
    if cfg["enabled"]:
        raise WriteRefused("switch \"XMX for every game\" off first")
    if cfg["driver_saved"] and cfg["driver"]["kind"] in ("stable", "package"):
        raise WriteRefused("choose another default driver first: the default is xess-xmx-linux's")
    return {"log": installer.remove_package(ctx.paths, installer.Manifest(ctx.paths.manifest))}


# --- the Intel driver: a game's own in its launch options, and the default for every game --------------------------

DRIVER_NAMES = {"system": "System", "stable": "Stable", "main": "Mesa main"}


def _driver_setup(ctx):
    pkg = _pkg_dir(ctx)
    return pkg, drivers.candidates(ctx, pkg)


def _resolve_driver(ctx, choice) -> Dict:
    """The configuration entry for a driver ID; refused when that driver is not there (never another one)."""
    if choice not in drivers.DRIVER_IDS:
        raise ValueError("unknown driver: %r" % (choice,))
    _pkg, cands = _driver_setup(ctx)
    c = cands[choice]
    if not c["available"]:
        raise WriteRefused("%s: %s" % (DRIVER_NAMES[choice], c["reason"]))
    if choice == "stable":
        drivers.write_stable_icd(ctx.paths, ctx.paths.pkg_dir())
    return drivers.config_driver(choice, cands)


def _config_id(ctx, cfg, cands) -> str:
    kind, icd = cfg["driver"]["kind"], cfg["driver"].get("icd")
    if kind in ("system", "stable"):
        return kind
    if kind == "package":
        return "stable" if icd == package.PACKAGE["stable"] else "custom"
    return drivers.identify(icd, cands, ctx.lib_dirs)["id"] if icd else "custom"


def _defaults(ctx, cands) -> Dict:
    """The default for every game: the saved one (main proposed until one is saved), what Steam runs with now."""
    f = globalmode.Files(ctx.paths)
    cfg = globalmode.load_config(f)
    env = session.steam_environ(ctx.proc)
    sub = {k: env[k] for k in session.VARS if k in env} if env is not None else None
    return {"selected": _config_id(ctx, cfg, cands) if cfg["driver_saved"] else "main",
            "saved": cfg["driver_saved"],
            "active": drivers.observe_env(sub, ctx, cands),
            "restart_needed": bool(globalmode.driver_restart_needed(f, cfg, sub))}


def driver_choices(ctx: report.Context, appid: Optional[int] = None, launch_options: Optional[str] = None) -> Dict:
    """The DriverPicker of the panel's contract: the three choices, the default for every game, and the game's own
    (launch_options: Steam's current ones; None when Steam did not answer)."""
    if launch_options is not None and not isinstance(launch_options, str):
        raise ValueError("launch options must be a string")
    pkg, cands = _driver_setup(ctx)
    out = {"choices": drivers.options(ctx, cands, pkg), "defaults": _defaults(ctx, cands), "game": None}
    if appid is None:
        return out
    if type(appid) is not int:
        raise ValueError("Invalid Steam app ID")
    g = report.installed(ctx, appid)
    if not g["found"]:
        raise WriteRefused(g["error"])
    st = state.load_game(ctx.paths, appid)
    a = drivers.analyze(launch_options, ctx, cands, st.get("driver"), (st.get("options") or {}).get("added"))
    if a["owner"] in ("plugin", "steam"):
        effective = a["pin"]
    elif a["owner"] == "inherited":
        effective = out["defaults"]["active"]
    else:
        effective = None
    out["game"] = {"appid": appid, "selected": a["selected"], "owner": a["owner"], "effective": effective,
                   "blocked": a["blocked"]}
    return out


@locked
def set_game_driver(ctx: report.Context, appid: int, choice: str, launch_options: str, replace_manual: bool = False,
                    running: bool = False) -> Dict:
    """A game's own driver from its next start: VK_DRIVER_FILES=<ICD> before %command% in its launch options (no
    launch wrapper), or "default" to take the game's choice out. Pending until confirm(), like the wrapper's edits.
    A choice made in Steam by hand is replaced or removed only with replace_manual, for exactly this input."""
    require_writes(ctx)
    if type(appid) is not int:
        raise ValueError("Invalid Steam app ID")
    if choice not in drivers.GAME_CHOICES:
        raise ValueError("unknown driver: %r" % (choice,))
    if running:
        raise WriteRefused("Close the game to change its driver.")
    if not isinstance(launch_options, str):
        raise WriteRefused("Steam did not answer")
    g = report.installed(ctx, appid)
    if not g["found"]:
        raise WriteRefused(g.get("error") or "game not found")
    st = state.load_game(ctx.paths, appid)
    if state.pending_options(st):
        raise WriteRefused("Launch options not confirmed. Retry first.")
    e = _driver_edit(ctx, st, launch_options, choice, bool(replace_manual))
    if e["changed"]:
        st.update(name=g["name"], install_path=g["install_path"])
        state.save_game(ctx.paths, st)
    return {"options": e["options"], "changed": e["changed"]}


def _driver_edit(ctx, st, current, choice, replace_manual):
    """Plan the edit and keep it in st (not saved): the record's pending (or removing) string, the word written, and
    for undo the string from before the plugin's first choice and a hand-written word it replaced."""
    _pkg, cands = _driver_setup(ctx)
    target = None
    if choice != "default":
        target = cands[choice]["icd"]
        _resolve_driver(ctx, choice)
    record = st.get("driver")
    o = st.get("options") or {}
    a = drivers.analyze(current, ctx, cands, record, o.get("added"))
    try:
        e = drivers.plan(current, a, choice, target, replace_manual)
        if choice == "default" and e["changed"] and a["owner"] == "plugin" and not record.get("displaced"):
            # the plugin's own choice out: the exact string from before it where Steam still has the plugin's
            e["options"] = drivers.restore(current, record) if a["stock"] is None else \
                (e["options"] if record.get("had_command", True) else drivers.strip_command(e["options"]))
    except launchopts.EditError as err:
        raise WriteRefused(str(err))
    if not e["changed"]:
        return e
    if record and a["owner"] == "plugin":
        rec = dict(record)
    else:
        rec = {"original": current, "applied": None, "had_command": e["had_command"], "displaced": e["displaced"]}
    prev = {k: v for k, v in (record or {}).items() if k != "prev"} or None
    rec.update(prev=prev, before=current, replace_manual=replace_manual)
    if choice == "default":
        rec.update(choice=None, token=None, pending=None, removing=e["options"], displaced=None)
    else:
        rec.update(choice=choice, token=e["token"], pending=e["options"], removing=None)
    st["driver"] = rec
    if e["stock"] and o.get("added"):
        old, new = e["stock"]
        o["added"] = [new if w == old else w for w in o["added"] if new or w != old]
        st["options"] = o
    return e


def _confirm_driver(ctx, st, read_back):
    d = st["driver"]
    expected = d["pending"] if d.get("pending") is not None else d.get("removing")
    ok = expected is not None and read_back == expected
    if ok and d.get("pending") is not None:
        st["driver"] = dict(d, applied=read_back, pending=None, prev=None, before=None, replace_manual=False)
    elif ok:
        st["driver"] = None
    if ok:
        state.save_game(ctx.paths, st)
    return {"ok": ok, "expected": expected, "read_back": read_back}


def _retry_driver(ctx, st, current):
    """The driver edit again against Steam's fresh options: with the player's consent to replace a hand-written
    choice only while Steam still has the string it was given for."""
    d = st["driver"]
    expected = d["pending"] if d.get("pending") is not None else d.get("removing")
    if current == expected:
        _confirm_driver(ctx, st, current)
        return {"changed": False, "options": current}
    choice = d.get("choice") if d.get("pending") is not None else "default"
    replace = bool(d.get("replace_manual") and current == d.get("before"))
    st["driver"] = d.get("prev")
    try:
        e = _driver_edit(ctx, st, current, choice, replace)
    except WriteRefused:
        st["driver"] = d
        raise
    if not e["changed"]:
        # Steam picks that driver already: through the word the plugin meant to write, or another one
        p = launchopts.parse(current)
        written = choice != "default" and any(w.text == d.get("token") for w in p.words[:p.command or 0])
        st["driver"] = dict(d, applied=current, pending=None, prev=None, before=None, replace_manual=False) \
            if written else (d.get("prev") if choice != "default" else None)
    state.save_game(ctx.paths, st)
    return {"changed": e["changed"], "options": e["options"]}


def set_default_driver(ctx: report.Context, choice: str, runner=None) -> Dict:
    """The default driver for every game (Game Mode's session), from the next start of Game Mode, with XMX on or off.
    Games with their own driver keep it."""
    require_writes(ctx)
    drv = _resolve_driver(ctx, choice)
    kw = {"runner": runner} if runner else {}
    try:
        return globalmode.set_driver(globalmode.Files(ctx.paths), ctx.steam_root, _pkg_dir(ctx), drv, PY_MODULES,
                                     system_icd=ctx.system_icd, sys_drm=ctx.sys_drm,
                                     steam_env=session.steam_environ(ctx.proc), **kw)
    except installer.SetupError as e:
        raise WriteRefused(str(e))


def _check_libraries(ctx, actions):
    libs = steam.library_paths(ctx.steam_root)
    for a in actions:
        lib = steam.library_of(a["path"])
        if lib and lib not in libs:
            raise WriteRefused("library offline: reconnect " + lib + " before removing files")
        if a["scope"].startswith("inject:") and os.path.realpath(a["path"]) != os.path.abspath(a["path"]):
            raise WriteRefused("link in the game folder: " + a["path"])
