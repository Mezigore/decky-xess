"""Launch checks and results for Steam's app lifetime notifications.

At Steam's start notification launch_check notes the run's start: the driver the game gets, the planned DirectX
version, the setup values a result is compared with later, and (while it runs) the Linux processes of the game. At
the exit notification run_result checks that run only: the XMX self-test, OptiScaler's log, the kernel's GPU resets.
A result for an older start never replaces a newer one."""

import json
import os
import threading
import time
from typing import Dict, List, Optional

from . import checks, drivers, gamefiles, kernel, launchopts, optiscaler, report, state, verify
from .sysutil import atomic_write, state_lock

SAME_START = 1.0     # seconds: Steam's start as the frontend saw it, sent twice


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


# --- the start of a run ----------------------------------------------------------------------------------------------

def _save_start(ctx, snap: Dict) -> None:
    ctx.starts[snap["appid"]] = snap
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        atomic_write(verify.start_path(ctx.paths, snap["appid"]), json.dumps(snap, indent=2) + "\n", 0o600)


def start_snapshot(ctx, game: Dict, st: Dict, launch_options: Optional[str], setup: Dict, since: float) -> Dict:
    """What the run starts with: frozen here, never taken from today's selection later."""
    m = report.installer.Manifest(ctx.paths.manifest)
    folder = optiscaler.injected_dir(m, game["appid"]) or \
        (st["settings"]["inject_dir"] if st["settings"]["inject"] else None) or None
    inj = dict(report.injected_facts(folder, report.package.installed_dir(ctx.paths)),
               bridge=bool(folder and os.path.isfile(os.path.join(folder, optiscaler.BRIDGE))))
    _pkg, cands = report.driver_setup(ctx)
    defaults = report.driver_defaults(ctx, cands)
    drv = report.with_detected(ctx, report.game_driver(ctx, launch_options, st, cands, defaults), setup, cands)
    values = report.setup_values(drv["effective"], setup["global"], st["settings"],
                                 "plugin" if launchopts.has_wrapper(launch_options or "") else "none",
                                 report.proton_display(ctx, setup, None), inj)
    return {"appid": game["appid"], "since": since, "time": time.time(), "driver": drv["effective"],
            "driver_owner": drv["owner"], "planned_api": report.planned_api(values), "setup": values,
            "install_path": game["install_path"], "exe": st["settings"].get("inject_exe") or None,
            "pids": [], "comms": []}


class Watch:
    """The game's Linux processes while it runs: their PIDs and comm names link the kernel's GPU reset lines to
    this run (the PID in Wine is another number). A light poll of /proc, faster in the first minute."""

    def __init__(self, ctx, snap: Dict):
        self.ctx, self.snap = ctx, snap
        self.stop = threading.Event()
        self.lock = threading.Lock()

    def scan(self) -> bool:
        found = kernel.game_processes(self.ctx.proc, self.snap["install_path"], [self.snap.get("exe") or ""])
        with self.lock:
            new = [p for p in found if p not in self.snap["pids"]]
            for p in new:
                self.snap["pids"].append(p)
                if found[p] and found[p] not in self.snap["comms"]:
                    self.snap["comms"].append(found[p])
        if new:
            try:
                _save_start(self.ctx, self.snap)
            except OSError:
                pass
        return bool(new)

    def run(self, limit: float = 12 * 3600) -> None:
        began = time.monotonic()
        while not self.stop.is_set() and time.monotonic() - began < limit:
            self.scan()
            self.stop.wait(2 if time.monotonic() - began < 60 else 10)


def _watch(ctx, snap: Dict) -> None:
    old = ctx.watches.pop(snap["appid"], None)
    if old:
        old.stop.set()
    w = Watch(ctx, snap)
    ctx.watches[snap["appid"]] = w
    w.scan()
    if ctx.watch:
        threading.Thread(target=w.run, name="decky-xess-watch-%d" % snap["appid"], daemon=True).start()


def launch_check(ctx: report.Context, appid: int, launch_options: Optional[str], since: Optional[float] = None) -> Dict:
    """At a game's start: what keeps XeSS from running on XMX in this run (the panel and a notice show it), and the
    start of the run (since: Steam's start time, the same the exit's run_result gets)."""
    game = report.installed(ctx, appid)
    problems: List[str] = []
    if not game["found"]:
        return {"appid": appid, "expects": False, "problems": []}
    st = state.load_game(ctx.paths, appid)
    settings = st["settings"]
    options = launch_options or ""
    rep = report.launch_setup(ctx, game, options)
    if since:
        snap = start_snapshot(ctx, game, st, launch_options, rep, float(since))
        _save_start(ctx, snap)
        _watch(ctx, snap)
    conf = state.read_conf(state.conf_path(ctx.paths, appid)) if launchopts.has_wrapper(options) else {}
    expects = expects_xmx(ctx, game, settings)
    if not expects and not conf:
        return {"appid": appid, "name": game["name"], "expects": False, "problems": []}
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


# --- the end of a run ------------------------------------------------------------------------------------------------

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


def _bound_start(ctx, appid: int, since: float) -> Optional[Dict]:
    """The start record of exactly this run (the same since), else None: a missed start is not invented."""
    snap = report.start_snapshot(ctx, appid)
    if snap and abs(snap["since"] - since) <= SAME_START:
        return snap
    return None


def _kernel_evidence(ctx, game: Dict, snap: Optional[Dict], start: float, end: Optional[float]) -> Dict:
    if not end:
        return {"gpu_check": "not_checked", "gpu_hang": None}
    pids = (snap or {}).get("pids") or []
    comms = (snap or {}).get("comms") or []

    def exes():
        names = [(snap or {}).get("exe")]
        names += [c["exe"] for c in optiscaler.exe_candidates(game["install_path"])]
        return [n for n in names if n]
    return kernel.check(start, end, pids, comms, exes, reader=ctx.kernel_log)


def run_result(ctx: report.Context, appid: int, since: float, end: Optional[float] = None) -> Dict:
    """After a run: did XeSS run on XMX (the layer's self-test answered after the start), what OptiScaler created,
    which DirectX version the game used, and whether the GPU driver reset the GPU for it (end: Steam's exit).
    Everything is read without the state lock (the kernel's journal can take seconds, the comm fallback scans the
    game folder); only the record is compared and written under it."""
    game = report.installed(ctx, appid)
    if not game["found"]:
        return {"appid": appid, "expects": False, "first_after_change": False}
    watch = ctx.watches.get(appid)
    snap = _bound_start(ctx, appid, since)
    if watch and watch.snap is snap:
        watch.stop.set()
        watch.scan()   # the last look: a process still exiting
        ctx.watches.pop(appid, None)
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
    # run says whether it created XeSS. Without injection there is no log to tell: unknown, not "unused".
    used: Optional[bool] = bool(created and created["xess"]) if settings["inject"] else None
    if status == "xmx" and used:
        text = "XeSS ran on XMX: OptiScaler created XeSS and the layer answered its self-test"
    evidence = _kernel_evidence(ctx, game, snap, start, end)
    expects = expects_xmx(ctx, game, settings)
    with state_lock(ctx.paths):
        previous = verify.saved_result(ctx.paths, appid)
        updated = state.load_game(ctx.paths, appid).get("updated")
        # A setting changed during play applies to the next launch.
        if updated and updated > since:
            updated = previous.get("settings_updated")
        first = not previous or previous.get("settings_updated") != updated
        result = dict(lr, appid=appid, name=game["name"], install_path=game["install_path"], expects=expects,
                      status=status, text=text, used=used, fallback=fallback, optiscaler=opti, time=time.time(),
                      settings_updated=updated, first_after_change=first,
                      start=start, end=end, api=(opti.get("api") if fresh else None),
                      driver=(snap or {}).get("driver"), planned_api=(snap or {}).get("planned_api"),
                      setup=(snap or {}).get("setup"), bound=snap is not None, **evidence)
        result = verify.normalize(result)
        newer = previous.get("start") and previous["start"] > since + SAME_START
        if newer:
            # a late answer for an older run: report it, keep the newer one
            result["stale"] = True
        elif not state.load_plugin_settings(ctx.paths)["read_only"]:
            verify.save_result(ctx.paths, result)
    return _reply(ctx, appid, result, snap)


def exit_facts(ctx, result: Dict, owner: Optional[str]) -> Dict:
    """The report facts the Use Mesa main rule reads, as they are at the exit: the game still has the driver it ran
    with (no driver edit while a game runs), and the choices as they are now. No game folder is read."""
    pkg, cands = report.driver_setup(ctx)
    return {"driver_state": {"effective": result.get("driver"), "owner": owner or "inherited", "unread": False,
                             "choices": drivers.options(ctx, cands, pkg)},
            "support": {"ok": True}, "run_setup": result.get("setup")}


def _reply(ctx, appid: int, result: Dict, snap: Optional[Dict]) -> Dict:
    """The RunReply: the record, offer_main (the same rule as the checklist's Use Mesa main at the exit) and the
    notice."""
    out = dict(result)
    offer = bool(result.get("gpu_hang")) and checks.offer_main(result, exit_facts(ctx, result, (snap or {}).get(
        "driver_owner")))
    out["offer_main"] = offer
    out["notice"] = checks.notice(result, expects=result["expects"], first=result["first_after_change"], offer=offer)
    return out
