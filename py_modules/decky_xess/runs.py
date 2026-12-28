"""Launch checks and results for Steam's app lifetime notifications."""

import os
import time
from typing import Dict

from . import gamefiles, launchopts, optiscaler, report, state, verify
from .sysutil import locked


def expects_xmx(ctx, game, settings) -> bool:
    """Overrides need XMX regardless of the game's DLLs. Otherwise remember only native XeSS presence."""
    if any(settings[k] for k in ("inject", "fg", "fsr_xess")):
        return True
    native = ctx.native
    key = report.install_key(game)
    cached = native.get(game["appid"])
    if cached and cached[0] == key:
        return cached[1]
    found = gamefiles.native_xess(game["install_path"])
    if key[1] is not None and found is not None:
        native[game["appid"]] = (key, found)
    return bool(found)


def launch_check(ctx: report.Context, appid: int, launch_options: str) -> Dict:
    """At a game's start: what keeps XeSS from running on XMX in this run (the panel and a notice show it)."""
    game = report.installed(ctx, appid)
    problems = []
    if not game["found"]:
        return {"appid": appid, "expects": False, "problems": []}
    settings = state.load_game(ctx.paths, appid)["settings"]
    conf = state.read_conf(state.conf_path(ctx.paths, appid)) if launchopts.has_wrapper(launch_options) else {}
    expects = expects_xmx(ctx, game, settings)
    if not expects and not conf:
        return {"appid": appid, "name": game["name"], "expects": False, "problems": []}
    rep = report.launch_setup(ctx, game, launch_options)
    g = rep["global"]
    if conf.get("INJECT") == "1" or conf.get("FSR") == "xess":
        rep["files"] = {"anticheat": gamefiles.anticheat(game["install_path"])}
    block = report.launch_block(rep, conf)
    if block:
        return {"appid": appid, "name": game["name"], "expects": True, "refused": True,
                "problems": [block["reason"]]}
    if expects:
        if g["config"]["enabled"] and not g["active"]:
            problems.append("XMX isn't active in Game Mode.")
        if not g["active"] and not settings["xmx"]:
            problems.append("XMX is off.")
        if rep["support"]["ok"] is False:
            problems.append("This graphics setup doesn't support XMX.")
        if rep.get("proton_hides_intel"):
            problems.append("Proton hides the Intel GPU.")
        pf = rep.get("proton_files")
        if pf and pf["igdext"] == "stock":
            problems.append("Proton needs XMX setup again.")
    return {"appid": appid, "name": game["name"], "expects": expects, "problems": problems}


def _dlss_only(root, settings):
    """Only a fresh, unused OptiScaler log with no NGX call needs this diagnosis."""
    exes = []
    files = gamefiles.scan(root, versions=False, exes=exes)
    names = {d["name"].lower() for d in files["dlls"]}
    if names & gamefiles.FSR_INPUTS:
        return False
    selected = report.selected_exe(root, optiscaler.exe_candidates(root, exes=exes), settings, {})
    found = optiscaler.scan_exe(os.path.join(root, selected["dir"], selected["exe"])) if selected else {}
    fsr, dlss = report.upscaler_inputs(names, found)
    return dlss and not fsr


@locked
def run_result(ctx: report.Context, appid: int, since: float) -> Dict:
    """After a run: did XeSS run on XMX (the layer's self-test answered after the start)?"""
    game = report.installed(ctx, appid)
    if not game["found"]:
        return {"appid": appid, "expects": False, "first_after_change": False}
    st = state.load_game(ctx.paths, appid)
    settings = st["settings"]
    lr = verify.last_run(appid, game["compatdata"], ctx.paths, since=since)
    start = lr["start"] or since
    opti = optiscaler.log_summary(settings.get("inject_dir") or None)
    status, text = lr["status"], lr["text"]
    fresh = bool(settings["inject"] and opti.get("log") and opti.get("mtime", 0) >= start)
    created = opti.get("created") if fresh else None
    fallback = None
    if created and not created["xess"] and status not in ("refused", "unchanged"):
        # OptiScaler upscaled with something else (its FSR 2.2 in DirectX 11 without the bridge: Alone in the
        # Dark, 2026-12-28); the XMX check may still pass, from XeSS loaded but not used
        fallback = {k: created[k] for k in ("name", "label", "reason")}
        status, text = "fallback", optiscaler.fallback_text(created)
    elif fresh and status == "no_canary" and not created:
        # No NGX call alone is normal in an FSR game. Even in a DLSS-only game a vendor lock is a possibility.
        if not opti.get("ngx_init") and _dlss_only(game["install_path"], settings):
            status, text = "dlss_hidden", "The game may hide DLSS on this GPU. Try GPU spoofing in Advanced."
        else:
            status, text = "not_used", "XeSS was not used in this run (choose DLSS or FSR in the game's menu)"
    # the XMX check alone also passes in a run that loads XeSS without upscaling with it; OptiScaler's log of this
    # run says whether it created XeSS
    used = bool(created and created["xess"])
    if status == "xmx" and used:
        text = "XeSS ran on XMX: OptiScaler created XeSS and the layer answered its self-test"
    previous = verify.saved_result(ctx.paths, appid)
    updated = st.get("updated")
    # A setting changed during play applies to the next launch.
    if updated and updated > since:
        updated = previous.get("settings_updated")
    first = not previous or previous.get("settings_updated") != updated
    result = dict(lr, appid=appid, name=game["name"], install_path=game["install_path"],
                  expects=expects_xmx(ctx, game, settings),
                  status=status, text=text, used=used, fallback=fallback, optiscaler=opti, time=time.time(),
                  settings_updated=updated, first_after_change=first)
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        verify.save_result(ctx.paths, result)
    return result
