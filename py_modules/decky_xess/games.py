"""Switching things on and off: per game (XeSS on XMX through the launch wrapper, OptiScaler in place of DLSS or
FSR), for every game (the global XMX mode), and the downloads.

Only the frontend can write Steam's launch options (SteamClient.Apps.SetAppLaunchOptions). So a switch that
changes them has two steps: the functions here do the file work, keep what they did in the game's state and
return the new string; the frontend writes it, reads it back and passes that to confirm(). Every write here needs
that the read-only mode (Advanced, off by default) is off."""

import glob
import json
import os
import re
import time
from contextlib import contextmanager
from typing import Dict, List, Optional

from . import globalmode, installer, launchopts, optiscaler, overlay, report, session, state, verify
from .sysutil import atomic_write, locked

PY_MODULES = os.path.dirname(os.path.abspath(__file__))


class WriteRefused(RuntimeError):
    pass


def require_writes(ctx: report.Context) -> None:
    if state.load_plugin_settings(ctx.paths)["read_only"]:
        raise WriteRefused("read-only mode is on (Advanced): the plugin changes nothing")


def _intel_first64(icds: List[Dict]) -> List[str]:
    intel = [i for i in icds if i["kind"] == "intel"]
    return [i["json"] for i in intel if str(i["arch"]) == "64"] + [i["json"] for i in intel if str(i["arch"]) != "64"]


def _game(ctx: report.Context, appid: int, launch_options: str, running: bool,
          compat_tool: Optional[str] = None) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    rep = report.game_report(ctx, appid, launch_options, False, compat_tool)
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    return rep


def _wrapper_on(ctx: report.Context, st: Dict, launch_options: str, rep: Dict, add_stock_icd: bool) -> Dict:
    """The wrapper in the launch options (pending until confirm()); nothing to write when it is there already."""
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
                         runner=None) -> Dict:
    """The frame generation multiplier for one game (XESS_FG), from its next start. In a game whose frame generation
    is FSR 3.1's, XeSS-FG takes its place (FSR=xess; not with OptiScaler in the game). The launch wrapper goes in
    when nothing else put it there, and out again with 0 when nothing else needs it."""
    notes = []
    rep = report.game_report(ctx, appid, launch_options)
    if fg and (rep.get("fg") or {}).get("single"):
        st = state.load_game(ctx.paths, appid)
        _plan_fg(ctx, st, launch_options, fg, rep)
        try:
            notes = installer.fetch_ffx(_pkg_dir(ctx), **({"runner": runner} if runner else {}))
        except installer.SetupError as e:
            raise WriteRefused(str(e))
    # A download can take minutes. Merge with the latest settings after it finishes.
    return _apply_fg(ctx, appid, launch_options, fg, wrapper_src, rep, notes)


def _plan_fg(ctx, st, launch_options, fg, rep):
    require_writes(ctx)
    s = state.check_settings(dict(st["settings"], fg=fg))
    _check_fg(s)
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    route = rep["fg"]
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
    st = state.load_game(ctx.paths, appid)
    st["settings"]["xmx"] = False
    if not _global_enabled(ctx):
        st["settings"].update(fg=0, fsr_xess=False)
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


@locked
def enable_inject(ctx: report.Context, appid: int, launch_options: str, opts: Dict, wrapper_src: str,
                  running: bool = False) -> Dict:
    rep = _game(ctx, appid, launch_options, running, opts.get("compat_tool"))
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
    cands = optiscaler.exe_candidates(rep["install_path"])
    exe_dir = opts.get("exe_dir")
    if exe_dir is None:
        if not cands:
            raise WriteRefused("no game executable found in %s" % rep["install_path"])
        exe_dir = cands[0]["dir"]
    optipatcher = bool(opts.get("optipatcher", int(appid) in optiscaler.OPTIPATCHER_GAMES))
    exe = next((os.path.join(rep["install_path"], c["dir"], c["exe"]) for c in cands if c["dir"] == exe_dir), "")
    plan = optiscaler.plan_for(exe, int(appid), opts.get("spoof"))
    bridge = os.path.join(_pkg_dir(ctx), "dx11bridge", "libxess_dx11.dll")
    out = _wrapper_on(ctx, st, launch_options, rep, add_stock_icd=bool(st["settings"]["xmx"]))
    with _file_changes(ctx, appid) as m:
        globalmode.install_cli(globalmode.Files(ctx.paths), PY_MODULES)
        res = optiscaler.inject(ctx.paths, appid, rep["install_path"], exe_dir, rep["files"]["anticheat"],
                                optipatcher, m, plan, bridge)
        s = state.check_settings(dict(st["settings"], inject=True, inject_dir=res["dir"], optipatcher=optipatcher,
                                      install_path=rep["install_path"], spoof=plan["spoof"], fsr_xess=False))
        installer.install_wrapper(wrapper_src, ctx.paths)
        _save_switch(ctx, st, s)
    return dict(out, notes=["OptiScaler %s in %s: %s" % (optiscaler.OPTISCALER["version"], res["dir"],
                                                         ", ".join(res["files"]))])


@locked
def remember_compat(ctx: report.Context, appid: int, previous: str, current: str) -> Dict:
    """The compatibility tool the game had before the plugin set another (Steam's internal names; "" is Steam's
    default). Kept until the injection is switched off, when the frontend puts it back."""
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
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
def disable_inject(ctx: report.Context, appid: int, launch_options: str, running: bool = False) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    st = state.load_game(ctx.paths, appid)
    compat = st.get("compat")
    st["settings"].update(inject=False, inject_dir="", optipatcher=False, spoof=False)
    res = _off_edit(st, st["settings"], launch_options)
    log = optiscaler.uninject(installer.Manifest(ctx.paths.manifest), appid)
    restore = {"compat_restore": compat["previous"]} if compat else {}
    _save_switch(ctx, st, st["settings"])
    return dict(res, notes=log, **restore)


def setup_tools(ctx: report.Context, **kw) -> Dict:
    require_writes(ctx)
    return optiscaler.fetch_tools(ctx.paths, **kw)


# --- XMX for every game: the global mode ---------------------------------------------------------------------------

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
    return globalmode.disable(globalmode.Files(ctx.paths), ctx.steam_root, **kw)


def global_status(ctx: report.Context) -> Dict:
    f = globalmode.Files(ctx.paths)
    env, _src = session.session_env(ctx.home, ctx.proc)
    st = globalmode.status(f, env)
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
    if expects:
        if g["config"]["enabled"] and not g["active"]:
            problems.append("XMX for every game is on but not active in this session (%s)"
                            % ((g.get("check") or {}).get("reason") or "restart Game Mode"))
        if not g["active"] and not rep["settings"]["xmx"]:
            problems.append("XMX is off: this game's XeSS runs on DP4a")
        if rep["support"]["ok"] is False:
            problems.append(rep["support"]["reason"])
        if rep.get("proton_hides_intel"):
            problems.append(report.PROTON_HIDES)
        pf = rep.get("proton_files")
        if pf and pf["igdext"] == "stock":
            problems.append("%s has its own igdext64.dll back (an update?)" % pf["name"])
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
        # OptiScaler logs each session: no upscaler created means the game's menu had no DLSS/FSR on, or the game
        # never loaded DLSS (no NVSDK_NGX_*_Init): it hides DLSS on this GPU
        if not opti.get("ngx_init"):
            status, text = "dlss_hidden", ("the game did not load DLSS: it hides DLSS on this GPU (vendor lock); "
                                           "GPU spoofing in Advanced may show it")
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
    result = dict(lr, appid=appid, name=rep["name"], expects=expects_xmx(rep), status=status, text=text,
                  used=used, optiscaler=opti, time=time.time(), settings_updated=updated, first_after_change=first)
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        verify.save_result(ctx.paths, result)
    return result


def enabled_games(ctx: report.Context) -> List[int]:
    out = []
    for p in glob.glob(os.path.join(ctx.paths.games, "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f) or {}
        except (OSError, ValueError):
            continue
        o = data.get("options") or {}
        s = data.get("settings") or {}
        if any(o.get(k) is not None for k in ("applied", "pending", "removing")) or s.get("inject") or \
                s.get("overlay"):
            out.append(int(os.path.basename(p)[:-5]))
    return sorted(out)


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

def _record_ids(ctx: report.Context) -> List[int]:
    ids = set()
    for pattern in (os.path.join(ctx.paths.games, "*.json"), os.path.join(ctx.paths.games, "*.conf"),
                    os.path.join(ctx.paths.runs, "*.run"), os.path.join(ctx.paths.runs, "*.result.json")):
        for p in glob.glob(pattern):
            name = os.path.basename(p).split(".")[0]
            if name.isdigit():
                ids.add(int(name))
    for a in installer.Manifest(ctx.paths.manifest).actions:
        sc = str(a.get("scope", ""))
        if sc.startswith("inject:") and sc[7:].isdigit():
            ids.add(int(sc[7:]))
        m = _PREFIX.search(a.get("path", ""))
        if m:
            ids.add(int(m.group(1)))
    return sorted(ids)


_PREFIX = re.compile(r"/steamapps/compatdata/(\d+)/")


def _installed(ctx: report.Context, appid: int) -> bool:
    from . import steam
    return any(os.path.isfile(os.path.join(lib, "steamapps", "appmanifest_%d.acf" % appid))
               for lib in steam.library_paths(ctx.steam_root))


def _leftover_dir(ctx: report.Context, appid: int) -> Optional[str]:
    """The game's old folder (a direct child of a library's steamapps/common) from the plugin's records."""
    from . import steam
    st = state.load_game(ctx.paths, appid)
    paths = [st["settings"].get("inject_dir") or ""]
    paths += [a["path"] for a in installer.Manifest(ctx.paths.manifest).scoped(optiscaler.scope(appid))]
    for lib in steam.library_paths(ctx.steam_root):
        common = os.path.realpath(os.path.join(lib, "steamapps", "common"))
        for p in paths:
            rp = os.path.realpath(p) if p else ""
            if rp.startswith(common + os.sep):
                top = os.path.join(common, rp[len(common) + 1:].split(os.sep)[0])
                if os.path.isdir(top):
                    return top
    return None


def _size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def uninstalled_games(ctx: report.Context) -> List[Dict]:
    """Games the plugin has records of whose appmanifest is gone from every library."""
    out = []
    if not ctx.steam_root:
        return out
    m = installer.Manifest(ctx.paths.manifest)
    for appid in _record_ids(ctx):
        if _installed(ctx, appid):
            continue
        d = _leftover_dir(ctx, appid)
        files = [a["path"] for a in m.scoped(optiscaler.scope(appid)) if os.path.exists(a["path"])]
        out.append({"appid": appid, "folder": d, "folder_size": _size(d) if d else 0,
                    "name": os.path.basename(d) if d else str(appid), "plugin_files": files})
    return out


@locked
def forget_uninstalled(ctx: report.Context, appid: int, remove_folder: bool = False) -> Dict:
    """For a game no longer installed: the plugin's files in its old folder (per the manifest), optionally the
    whole leftover folder, and every record of the plugin's. The frontend then resets the game's launch options
    and compatibility tool in Steam (both to "")."""
    import shutil
    require_writes(ctx)
    appid = int(appid)
    if _installed(ctx, appid):
        raise WriteRefused("the game is installed: switch the plugin off in it instead")
    folder = _leftover_dir(ctx, appid)
    log = optiscaler.uninject(installer.Manifest(ctx.paths.manifest), appid)
    if remove_folder and folder:
        from . import steam
        commons = [os.path.realpath(os.path.join(lib, "steamapps", "common"))
                   for lib in steam.library_paths(ctx.steam_root)]
        if os.path.dirname(os.path.realpath(folder)) not in commons or os.path.islink(folder):
            raise WriteRefused("%s is not a game folder of a Steam library; left as it is" % folder)
        shutil.rmtree(folder)
        log.append("removed " + folder)
    from . import overlay
    for p in (state.game_path(ctx.paths, appid), state.conf_path(ctx.paths, appid), verify.run_path(ctx.paths, appid),
              verify.result_path(ctx.paths, appid), overlay.config_path(ctx.paths, appid),
              verify.hook_log_path(ctx.paths, appid)):
        if os.path.exists(p):
            os.unlink(p)
            log.append("removed " + p)
    m = installer.Manifest(ctx.paths.manifest)
    for a in list(m.scoped(optiscaler.scope(appid))):
        m.drop(a)
    # the shim the global mode put into the game's prefix (Steam usually deletes the prefix with the game)
    log += installer.undo(m, None, match=lambda a: "/steamapps/compatdata/%d/" % appid in a.get("path", ""))
    return {"appid": appid, "log": log, "options_reset": "", "compat_reset": ""}
