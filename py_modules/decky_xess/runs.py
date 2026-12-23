"""Launch checks and results for Steam's app lifetime notifications."""

import time
from typing import Dict

from . import optiscaler, report, state, verify
from .sysutil import locked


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
