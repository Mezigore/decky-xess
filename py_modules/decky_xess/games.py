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
import time
from contextlib import contextmanager
from typing import Dict, List, Optional

from . import globalmode, installer, launchopts, optiscaler, overlay, report, session, state, steam, verify
from .sysutil import atomic_write, locked, run, state_lock

PY_MODULES = os.path.dirname(os.path.abspath(__file__))
WRAPPER_SRC = os.path.join(os.path.dirname(os.path.dirname(PY_MODULES)), "bin", "decky-xess-run")


class WriteRefused(RuntimeError):
    pass


def require_writes(ctx: report.Context) -> None:
    if state.load_plugin_settings(ctx.paths)["read_only"]:
        raise WriteRefused("read-only mode is on (Advanced): the plugin changes nothing")


def _refresh_confs(ctx, configs):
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
        changed += state.write_conf(ctx.paths, appid, s, conf.get("PKG") or _pkg_dir(ctx), require_xmx=required)
    return changed


def refresh_runtime(ctx: report.Context, runner=run) -> Dict:
    """Bring installed launch helpers up to date without enabling anything or changing Steam settings."""
    paths = ctx.paths
    f = globalmode.Files(paths)
    changed = {"cli_and_lib": False, "wrapper": False, "units": 0, "hooks": 0, "confs": 0}
    if not os.path.isdir(paths.base):
        return changed
    if state.load_plugin_settings(paths)["read_only"]:
        return {"skipped": "read-only mode"}
    try:
        with state_lock(paths):
            if state.load_plugin_settings(paths)["read_only"]:
                return {"skipped": "read-only mode"}
            configs = {i: state.read_conf(state.conf_path(paths, i)) for i in state.game_ids(paths)
                       if os.path.isfile(state.conf_path(paths, i)) and os.path.isfile(state.game_path(paths, i))}
            wrapper = os.path.isfile(paths.wrapper)
            # Older per-game installs could have injection without a CLI. Upgrade that runtime as a pair:
            # the new wrapper must never be published before its anti-cheat command is available.
            needs_cli = wrapper and any(c.get("INJECT") == "1" or c.get("FSR") == "xess" for c in configs.values())
            if needs_cli or os.path.isfile(f.cli) or os.path.isdir(os.path.join(f.lib, "decky_xess")):
                changed["cli_and_lib"] = globalmode.install_cli(f, PY_MODULES)
            if wrapper:
                changed["wrapper"] = installer.install_wrapper(WRAPPER_SRC, paths)
            cfg = globalmode.load_config(f)
            if cfg["enabled"]:
                if ctx.steam_root:
                    changed["units"] = globalmode.install_units(f, ctx.steam_root, existing_only=True)
                m = installer.Manifest(paths.manifest)
                changed["hooks"] = sum(installer.refresh_hook(a, cfg["pkg"] or _pkg_dir(ctx), m)
                                       for a in m.actions if a["kind"] == "hook")
            changed["confs"] = _refresh_confs(ctx, configs)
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
    rep = report.game_report(ctx, appid, launch_options, False, compat_tool, choice)
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    return rep


def _wrapper_on(ctx: report.Context, st: Dict, launch_options: str, rep: Dict, add_stock_icd: bool) -> Dict:
    """The wrapper in the launch options (pending until confirm()); nothing to write when it is there already."""
    st.update(name=rep["name"], install_path=rep["install_path"])
    stock_icd = None
    env = launchopts.environment(launch_options, ctx.home)
    var = next((v for v in launchopts.DRIVER_VARS if env.get(v)), None)
    if add_stock_icd and var:
        intel = _intel_first64(rep["driver"]["icd_info"])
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
    return ctx.paths.pkg_dir()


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
        rep = report.game_report(ctx, appid, launch_options)
        if not rep.get("found"):
            raise WriteRefused(rep.get("error") or "game not found")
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
    rep = report.game_report(ctx, appid, launch_options)
    if fg and (rep.get("fg") or {}).get("single"):
        st = state.load_game(ctx.paths, appid)
        _plan_fg(ctx, st, launch_options, fg, rep)
        try:
            notes = installer.fetch_ffx(_pkg_dir(ctx), progress=progress, **({"runner": runner} if runner else {}))
        except installer.SetupError as e:
            raise WriteRefused(str(e))
    # A download can take minutes. Merge with the latest settings after it finishes.
    return _apply_fg(ctx, appid, launch_options, fg, wrapper_src, rep, notes)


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
    if current_options == pending["expected"]:
        if pending["kind"] == "off":
            st["options"] = None
        else:
            st["options"].update(pending=None, applied=current_options)
        res = {"changed": False, "options": current_options}
    elif pending["kind"] == "off":
        res = _wrapper_off(st, current_options)
    else:
        rep = _game(ctx, appid, current_options, False)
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
        rep = report.game_report(ctx, appid, launch_options)
        if not rep.get("found") or not rep["xess_latest"]["allowed"]:
            raise WriteRefused("no newer XeSS for this game: " + (rep.get("xess_latest") or {}).get("reason", ""))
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


def global_enable(ctx: report.Context, choice: Dict, runner=None) -> Dict:
    require_writes(ctx)
    pkg = _pkg_dir(ctx)
    if not report.package.state(pkg)["ready"]:
        raise WriteRefused("set up xess-xmx-linux in the plugin first")
    if not ctx.steam_root:
        raise WriteRefused("Steam folder not found")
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
    st["choices"] = globalmode.driver_choices(ctx.home, _pkg_dir(ctx) if report.package.state(_pkg_dir(ctx))["present"]
                                              else None, ctx.system_icd)
    st["tools"] = optiscaler.tools_state(ctx.paths)
    st["package"] = report.package.state(_pkg_dir(ctx))
    return st


def restart_game_mode(ctx: report.Context, runner=None) -> Dict:
    require_writes(ctx)
    rc, out = globalmode.restart_game_mode(**({"runner": runner} if runner else {}))
    if rc:
        return {"ok": False, "error": "Game Mode restart failed (exit %d): %s" % (rc, out.strip()[-300:])}
    return {"ok": True, "out": out.strip()[-300:]}


# --- before and after a run ----------------------------------------------------------------------------------------

def expects_xmx(rep: Dict) -> bool:
    """Native XeSS, OptiScaler and frame generation all need XMX."""
    if any(rep["settings"].get(k) for k in ("inject", "fg", "fsr_xess")):
        return True
    return any(d["name"].lower() in ("libxess.dll", "libxess_dx11.dll") for d in rep["files"]["dlls"])


def launch_check(ctx: report.Context, appid: int, launch_options: str) -> Dict:
    """At a game's start: what keeps XeSS from running on XMX in this run (the panel and a notice show it)."""
    rep = report.game_report(ctx, appid, launch_options, True)
    problems = []
    if not rep.get("found"):
        return {"appid": appid, "expects": False, "problems": []}
    g = rep["global"]
    expects = expects_xmx(rep)
    if rep["launch_block"]:
        return {"appid": appid, "name": rep["name"], "expects": True, "refused": True,
                "problems": [rep["launch_block"]["reason"]]}
    if expects:
        if g["config"]["enabled"] and not g["active"]:
            problems.append("XMX isn't active in Game Mode.")
        if not g["active"] and not rep["settings"]["xmx"]:
            problems.append("XMX is off.")
        if rep["support"]["ok"] is False:
            problems.append("This graphics setup doesn't support XMX.")
        if rep.get("proton_hides_intel"):
            problems.append("Proton hides the Intel GPU.")
        pf = rep.get("proton_files")
        if pf and pf["igdext"] == "stock":
            problems.append("Proton needs XMX setup again.")
    return {"appid": appid, "name": rep.get("name"), "expects": expects, "problems": problems}


@locked
def run_result(ctx: report.Context, appid: int, since: float) -> Dict:
    """After a run: did XeSS run on XMX (the layer's self-test answered after the start)?"""
    rep = report.game_report(ctx, appid, "", False)
    if not rep.get("found"):
        return {"appid": appid, "expects": False, "first_after_change": False}
    lr = verify.last_run(appid, rep["compatdata"], ctx.paths, ctx.journal, since=since)
    start = lr["start"] or since
    opti = optiscaler.log_summary(rep["settings"].get("inject_dir") or None)
    status, text = lr["status"], lr["text"]
    if rep["settings"].get("inject") and status == "no_canary" and opti.get("log") and \
            opti.get("mtime", 0) >= start and not opti.get("upscaler"):
        # No NGX call alone is normal in an FSR game. Even in a DLSS-only game a vendor lock is a possibility.
        if not opti.get("ngx_init") and rep["dlss_evidence"] and not rep["has_fsr"]:
            status, text = "dlss_hidden", "The game may hide DLSS on this GPU. Try GPU spoofing in Advanced."
        else:
            status, text = "not_used", "XeSS was not used in this run (choose DLSS or FSR in the game's menu)"
    # the XMX check alone also passes in a run that loads XeSS without upscaling with it; OptiScaler's log of this
    # run says whether it created XeSS
    used = bool(rep["settings"].get("inject") and opti.get("upscaler") and opti.get("mtime", 0) >= start)
    if status == "xmx" and used:
        text = "XeSS ran on XMX: OptiScaler created XeSS and the layer answered its self-test"
    previous = verify.saved_result(ctx.paths, appid)
    updated = state.load_game(ctx.paths, appid).get("updated")
    # A setting changed during play applies to the next launch.
    if updated and updated > since:
        updated = previous.get("settings_updated")
    first = not previous or previous.get("settings_updated") != updated
    result = dict(lr, appid=appid, name=rep["name"], install_path=rep["install_path"], expects=expects_xmx(rep),
                  status=status, text=text, used=used, optiscaler=opti, time=time.time(), settings_updated=updated,
                  first_after_change=first)
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        verify.save_result(ctx.paths, result)
    return result


def enabled_games(ctx: report.Context) -> List[int]:
    return [appid for appid in state.game_ids(ctx.paths) if _needs_options(ctx, state.load_game(ctx.paths, appid))]


def _needs_options(ctx, st):
    return bool(st.get("options") or os.path.isfile(state.conf_path(ctx.paths, st["appid"])) or
                any(st["settings"][k] for k in ("xmx", "inject", "overlay", "fg", "fsr_xess")))


def setup_package(ctx: report.Context, wrapper_src: str, **kw) -> Dict:
    require_writes(ctx)
    return installer.setup_package(ctx.paths, wrapper_src, **kw)


@locked
def remove_package(ctx: report.Context) -> Dict:
    require_writes(ctx)
    busy = enabled_games(ctx)
    if busy:
        raise WriteRefused("switch the plugin off in these games first: %s" % ", ".join(map(str, busy)))
    if globalmode.load_config(globalmode.Files(ctx.paths))["enabled"]:
        raise WriteRefused("switch \"XMX for every game\" off first")
    return {"log": installer.remove_package(ctx.paths, installer.Manifest(ctx.paths.manifest))}


# --- games uninstalled since -------------------------------------------------------------------------------------

def _record_ids(ctx: report.Context, m: installer.Manifest) -> List[int]:
    ids = set(state.game_ids(ctx.paths))
    for pattern in (os.path.join(ctx.paths.runs, "*.run"), os.path.join(ctx.paths.runs, "*.result.json")):
        for p in glob.glob(pattern):
            name = os.path.basename(p).split(".")[0]
            if name.isdigit():
                ids.add(int(name))
    for a in m.actions:
        sc = str(a.get("scope", ""))
        if sc.startswith("inject:") and sc[7:].isdigit():
            ids.add(int(sc[7:]))
    return sorted(ids)


_PREFIX = re.compile(r"/steamapps/compatdata/(\d+)/")


def _installed(libs: Dict, appid: int) -> bool:
    return any(os.path.lexists(os.path.join(lib, "steamapps", "appmanifest_%d.acf" % appid)) for lib in libs)


def _prune_prefixes(m, libs, ids):
    """Global mode touches prefixes even for games the panel has never managed."""
    gone = set()
    for a in m.scoped(globalmode.SCOPE):
        path = a["path"]
        match = _PREFIX.search(path)
        if not match or int(match.group(1)) in ids:
            continue
        lib = steam.library_of(path)
        if lib not in libs or not steam.available(lib):
            continue
        try:
            os.lstat(path[:match.end() - 1])
        except FileNotFoundError:
            gone.add(id(a))
        except OSError:
            pass
    if gone:
        m.actions = [a for a in m.actions if id(a) not in gone]
        m.save()


def _leftover(ctx, appid, m, libs):
    if _installed(libs, appid):
        raise WriteRefused("the game is installed: switch the plugin off in it instead")
    st = state.load_game(ctx.paths, appid)
    last = verify.saved_result(ctx.paths, appid)
    files = [a["path"] for a in m.scoped(optiscaler.scope(appid))]
    install = st.get("install_path") or st["settings"]["install_path"] or last.get("install_path")
    paths = [p for p in [install, st["settings"]["inject_dir"], *files] if p]
    missing = steam.missing_state(libs, appid, paths)
    if missing != "uninstalled":
        raise WriteRefused(missing + ": cannot verify the uninstall")
    folders = set()
    for p in paths:
        common = os.path.join(steam.library_of(p), "steamapps", "common")
        rel = os.path.relpath(p, common)
        folder = os.path.join(common, rel.split(os.sep)[0])
        if rel in (".", "..") or rel.startswith("../") or os.path.islink(folder) or \
                os.path.realpath(p) != os.path.abspath(p) or (p == install and os.path.normpath(p) != folder):
            raise WriteRefused("not a direct game folder or a link: " + p)
        folders.add(folder)
    if len(folders) > 1:
        raise WriteRefused("more than one recorded game folder")
    folder = next(iter(folders), None)
    if folder and os.path.isdir(folder):
        for lib in libs:
            if not steam.available(lib):
                continue
            for mf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
                info = steam.read_manifest(mf)
                if not info or not info["installdir"]:
                    raise WriteRefused("cannot check folder ownership: " + mf)
                owner = os.path.realpath(os.path.join(lib, "steamapps", "common", info["installdir"]))
                if os.path.commonpath([folder, owner]) in (folder, owner):
                    raise WriteRefused("another installed app uses this folder: " + info["appid"])
    else:
        folder = None
    return {"appid": appid, "folder": folder, "plugin_files": [p for p in files if os.path.exists(p)],
            "name": st.get("name") or last.get("name") or (os.path.basename(folder) if folder else str(appid))}


def _checked_leftover(ctx, appid, m):
    if appid not in _record_ids(ctx, m):
        raise WriteRefused("no per-game record")
    return _leftover(ctx, appid, m, steam.libraries(ctx.steam_root))


def leftover_size(ctx: report.Context, appid: int) -> Dict:
    folder = _checked_leftover(ctx, appid, installer.Manifest(ctx.paths.manifest))["folder"]
    return {"folder": folder, "folder_size": _size(folder) if folder else 0}


def _size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


@locked
def uninstalled_games(ctx: report.Context) -> List[Dict]:
    """Only offer cleanup when we know the game's library is still here."""
    out = []
    if not ctx.steam_root:
        return out
    m = installer.Manifest(ctx.paths.manifest)
    libs = steam.libraries(ctx.steam_root)
    ids = _record_ids(ctx, m)
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        _prune_prefixes(m, libs, ids)
    for appid in ids:
        try:
            out.append(_leftover(ctx, appid, m, libs))
        except WriteRefused:
            continue
    return out


def _remove_records(ctx, appid):
    log = []
    for p in (state.game_path(ctx.paths, appid), state.conf_path(ctx.paths, appid), verify.run_path(ctx.paths, appid),
              verify.result_path(ctx.paths, appid), overlay.config_path(ctx.paths, appid),
              verify.hook_log_path(ctx.paths, appid)):
        if os.path.exists(p):
            os.unlink(p)
            log.append("removed " + p)
    return log


def _steam_restore(st, current_options, current_tool):
    options, compat = st.get("options") or {}, st.get("compat")
    owned = options.get("original") is not None or options.get("added")
    if (owned and current_options is None) or (compat and current_tool is None):
        raise WriteRefused("Steam did not answer")
    return {"options_reset": _restore(options, current_options) if owned else None,
            "compat_reset": compat["previous"] if compat and current_tool == compat["set"] else None}


@locked
def forget_uninstalled(ctx: report.Context, appid: int, remove_folder: bool = False,
                       current_options: Optional[str] = None, current_tool: Optional[str] = None) -> Dict:
    """Return Steam edits first. Repeat with verified readbacks before forgetting the only undo record."""
    require_writes(ctx)
    appid = int(appid)
    m = installer.Manifest(ctx.paths.manifest)
    folder = _checked_leftover(ctx, appid, m)["folder"]
    if remove_folder and not folder:
        raise WriteRefused("no leftover game folder")
    edits = _steam_restore(state.load_game(ctx.paths, appid), current_options, current_tool)
    result = dict(edits, appid=appid, log=[], done=False)
    if edits["options_reset"] not in (None, current_options) or edits["compat_reset"] not in (None, current_tool):
        return result
    log = optiscaler.uninject(m, appid)
    if remove_folder:
        shutil.rmtree(folder)
        log.append("removed " + folder)
    libs = steam.library_paths(ctx.steam_root)
    log += installer.undo(m, match=lambda a: "/steamapps/compatdata/%d/" % appid in a["path"] and
                          steam.library_of(a["path"]) in libs)
    return dict(result, done=True, log=log + _remove_records(ctx, appid))


# --- return to stock while the panel can still reach Steam -----------------------------------------------------

def _steam_games(ctx):
    for appid in state.game_ids(ctx.paths):
        st = state.load_game(ctx.paths, appid)
        if _needs_options(ctx, st) or st.get("compat"):
            yield st


def _check_libraries(ctx, actions):
    libs = steam.library_paths(ctx.steam_root)
    for a in actions:
        lib = steam.library_of(a["path"])
        if lib and lib not in libs:
            raise WriteRefused("library offline: reconnect " + lib + " before removing files")
        if a["scope"].startswith("inject:") and os.path.realpath(a["path"]) != os.path.abspath(a["path"]):
            raise WriteRefused("link in the game folder: " + a["path"])


@locked
def remove_everything_plan(ctx: report.Context, current: Optional[Dict] = None) -> Dict:
    """First list the Steam fields to read, then produce exact edits from those reads."""
    require_writes(ctx)
    _check_libraries(ctx, installer.Manifest(ctx.paths.manifest).actions)
    steps = []
    names = _names(ctx)
    for st in _steam_games(ctx):
        appid = st["appid"]
        step = {"step": "game", "appid": appid, "name": names.get(appid) or st.get("name") or str(appid),
                "updated": st.get("updated"), "needs_options": _needs_options(ctx, st), "needs_tool": bool(st.get("compat"))}
        if current is not None:
            values = current.get(str(appid)) or {}
            options = values.get("options")
            if step["needs_options"] and not isinstance(options, str):
                raise WriteRefused("Steam did not answer for " + step["name"])
            step.update(_steam_restore(st, options, values.get("tool")))
            if step["options_reset"] is None and options and launchopts.has_wrapper(options):
                raise WriteRefused("Remove the manually added decky-xess-run in Steam for " + step["name"])
        steps.append(step)
    steps.extend({"step": name} for name in ("global_off", "remove_package", "remove_tools"))
    return {"steps": steps}


def _unconfirmed(ctx, confirmed):
    left = []
    for st in _steam_games(ctx):
        appid = st["appid"]
        read = confirmed.get(str(appid))
        if not isinstance(read, dict) or read.get("updated") != st.get("updated"):
            left.append(appid)
            continue
        options, tool = read.get("options"), read.get("tool")
        if _needs_options(ctx, st) and (not isinstance(options, str) or launchopts.has_wrapper(options)):
            left.append(appid)
            continue
        if st.get("compat") and not isinstance(tool, str):
            left.append(appid)
            continue
        edits = _steam_restore(st, options, tool)
        if edits["options_reset"] not in (None, options) or edits["compat_reset"] not in (None, tool):
            left.append(appid)
    return left


def remove_everything_finish(ctx: report.Context, confirmed: Dict, runner=None) -> Dict:
    """Keep the wrapper and all undo records until Steam is clear, including across the systemctl wait."""
    f = globalmode.Files(ctx.paths)
    result = {"ok": False, "left": [], "log": [], "restart_needed": False}

    def ready():
        require_writes(ctx)
        left = _unconfirmed(ctx, confirmed)
        if left:
            result.update(left=left, error="Steam restore unconfirmed: " + ", ".join(map(str, left)))
            return False
        _check_libraries(ctx, installer.Manifest(ctx.paths.manifest).actions)
        return True

    with state_lock(ctx.paths):
        if not ready():
            return result
        units = (f.dropin, f.path_unit, f.service_unit)
        active = globalmode.load_config(f)["enabled"] or any(os.path.exists(p) for p in units)
        result["restart_needed"] = globalmode.status(f, session.steam_environ(ctx.proc))["active"]
    if active:
        off = globalmode.disable(f, ctx.steam_root, **({"runner": runner} if runner else {}))
        result.update(global_change=off, restart_needed=True)
        if not off["ok"]:
            return dict(result, error=off["error"])
    with state_lock(ctx.paths):
        if not ready():
            return result
        if globalmode.load_config(f)["enabled"]:
            raise WriteRefused("Global mode was switched on again; retry removal")
        m = installer.Manifest(ctx.paths.manifest)
        ids = _record_ids(ctx, m)
        log = installer.remove_package(ctx.paths, m)
        for appid in ids:
            log += _remove_records(ctx, appid)
        for path in (os.path.join(ctx.paths.base, "tools"), f.run):
            if os.path.isdir(path):
                shutil.rmtree(path)
                log.append("removed " + path)
        for path in (f.config, m.path, m.path + ".bak"):
            if os.path.isfile(path):
                os.unlink(path)
                log.append("removed " + path)
        return dict(result, ok=True, log=log)
