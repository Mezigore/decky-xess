"""Switching XeSS on XMX on and off for one game, and setting the package up or removing it.

Only the frontend can write Steam's launch options (SteamClient.Apps.SetAppLaunchOptions). So a switch has two
steps: enable()/disable() do the file work, keep what they did in the game's state and return the new string;
the frontend writes it, reads it back and passes that to confirm(). Every write here needs the developer switch
("enable writes"), which is off by default."""

import glob
import json
import os
from typing import Dict, List

from . import installer, launchopts, report, state


class WriteRefused(RuntimeError):
    pass


def require_writes(ctx: report.Context) -> None:
    if not state.load_plugin_settings(ctx.paths)["dev_writes"]:
        raise WriteRefused("writes are off: switch on \"Developer: enable writes\" first")


def _intel_first64(icds: List[Dict]) -> List[str]:
    intel = [i for i in icds if i["kind"] == "intel"]
    return [i["json"] for i in intel if str(i["arch"]) == "64"] + [i["json"] for i in intel if str(i["arch"]) != "64"]


def enable(ctx: report.Context, appid: int, launch_options: str, settings: Dict, wrapper_src: str,
           running: bool = False) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    rep = report.game_report(ctx, appid, launch_options)
    if not rep.get("found"):
        raise WriteRefused(rep.get("error") or "game not found")
    if rep["support"]["ok"] is not True:
        raise WriteRefused("XeSS on XMX is not available: " + rep["support"]["reason"])
    pkg = rep["package"]
    if not (pkg["managed"] and pkg["ready"]):
        raise WriteRefused("set up xess-xmx-linux in the plugin first")
    s = state.check_settings(dict(settings, xmx=True))
    if s["xess_latest"] and not rep["xess_latest"]["allowed"]:
        raise WriteRefused("no newer XeSS for this game: " + rep["xess_latest"]["reason"])
    proton_dir = (rep.get("proton") or {}).get("dir")
    if not proton_dir or not os.path.isdir(proton_dir) or not rep.get("compatdata"):
        raise WriteRefused("start the game once with Proton first")

    # XMX_STOCK_ICD gets the same text as the game's driver variable, or only its Intel ICDs when it lists more
    stock_icd = None
    env = launchopts.environment(launch_options, ctx.home)
    var = next((v for v in launchopts.DRIVER_VARS if env.get(v)), None)
    if var:
        intel = _intel_first64(rep["driver"]["icd_info"])
        if intel and [p for p in env[var].split(":") if p] != intel:
            stock_icd = ":".join(intel)
    try:
        edit = launchopts.apply(launch_options, ctx.paths.wrapper, stock_icd)
    except launchopts.EditError as e:
        raise WriteRefused(str(e))

    m = installer.Manifest(ctx.paths.manifest)
    installer.install_wrapper(wrapper_src, ctx.paths)
    notes = installer.shim_proton(proton_dir, pkg["dir"], m)
    notes += installer.shim_prefix(rep["compatdata"], pkg["dir"], m)
    state.write_conf(ctx.paths, appid, s, pkg["dir"])

    st = state.load_game(ctx.paths, appid)
    if edit.changed:
        st["options"] = {"original": launch_options, "applied": None, "pending": edit.options,
                         "added": edit.added, "had_command": edit.had_command, "removing": None}
    elif not st.get("options"):
        # the wrapper was there already (put in by hand): undo can only take the plugin's words out
        st["options"] = {"original": None, "applied": launch_options, "pending": None, "added": None,
                         "had_command": True, "removing": None}
    st["settings"] = s
    state.save_game(ctx.paths, st)
    return {"options": edit.options, "changed": edit.changed, "notes": notes}


def disable(ctx: report.Context, appid: int, launch_options: str, running: bool = False) -> Dict:
    require_writes(ctx)
    if running:
        raise WriteRefused("close the game first")
    st = state.load_game(ctx.paths, appid)
    o = st.get("options") or {}
    try:
        new = launchopts.restore(launch_options, o.get("applied"), o.get("original"), o.get("added"),
                                 o.get("had_command", True))
    except launchopts.EditError as e:
        raise WriteRefused(str(e))
    st["settings"]["xmx"] = False
    # XMX=0 first: should the launch options keep the wrapper, it starts the game unchanged
    conf = state.read_conf(state.conf_path(ctx.paths, appid))
    state.write_conf(ctx.paths, appid, st["settings"], conf.get("PKG", ""))
    o.update(pending=None, removing=new)
    st["options"] = o
    state.save_game(ctx.paths, st)
    return {"options": new, "changed": new != launch_options}


def confirm(ctx: report.Context, appid: int, read_back: str) -> Dict:
    """What the frontend read back after writing: the switch is done when it is the string prepared."""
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
    state.save_game(ctx.paths, st)
    return {"ok": ok, "expected": expected, "read_back": read_back}


def update_settings(ctx: report.Context, appid: int, settings: Dict, launch_options: str) -> Dict:
    """Frame generation and the newer XeSS of a game that has XMX on: only the wrapper's file changes."""
    require_writes(ctx)
    st = state.load_game(ctx.paths, appid)
    s = state.check_settings(dict(settings, xmx=st["settings"]["xmx"]))
    if s["xess_latest"]:
        rep = report.game_report(ctx, appid, launch_options)
        if not rep.get("found") or not rep["xess_latest"]["allowed"]:
            raise WriteRefused("no newer XeSS for this game: " + (rep.get("xess_latest") or {}).get("reason", ""))
    st["settings"] = s
    conf = state.read_conf(state.conf_path(ctx.paths, appid))
    if conf:
        state.write_conf(ctx.paths, appid, s, conf.get("PKG", ""))
    state.save_game(ctx.paths, st)
    return s


def enabled_games(ctx: report.Context) -> List[int]:
    out = []
    for p in glob.glob(os.path.join(ctx.paths.games, "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                o = (json.load(f) or {}).get("options") or {}
        except (OSError, ValueError):
            continue
        if any(o.get(k) is not None for k in ("applied", "pending", "removing")):
            out.append(int(os.path.basename(p)[:-5]))
    return sorted(out)


def setup_package(ctx: report.Context, wrapper_src: str, **kw) -> Dict:
    require_writes(ctx)
    return installer.setup_package(ctx.paths, wrapper_src, **kw)


def remove_package(ctx: report.Context) -> Dict:
    require_writes(ctx)
    busy = enabled_games(ctx)
    if busy:
        raise WriteRefused("switch XeSS on XMX off in these games first: %s" % ", ".join(map(str, busy)))
    return {"log": installer.remove_package(ctx.paths, installer.Manifest(ctx.paths.manifest))}
