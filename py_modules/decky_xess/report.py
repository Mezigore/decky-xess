"""Everything the panel shows about one game, as plain data."""

import copy
import os
import time
from typing import Callable, Dict, List, Optional

from . import driver, gamefiles, globalmode, gpu, installer, launchopts, optiscaler, package, pe, session, shims, state, \
    steam, verify

XESS_LATEST_BELOW = "2.0.2.68"
PROTON_HIDES = "This Proton hides the Intel GPU from XeSS. Use Proton Experimental."
REPORT_SECONDS = 3


class Context:
    def __init__(self, home: str, paths: Optional[package.Paths] = None, steam_root: Optional[str] = None,
                 sys_drm: str = gpu.SYS_DRM, system_icd: str = driver.SYSTEM_ICD, lib_dirs=driver.LIB_DIRS,
                 proc: str = "/proc", journal: Optional[Callable[[float], List[str]]] = None):
        self.home = home
        self.paths = paths or package.Paths(home)
        self._steam_root = steam_root
        self.sys_drm = sys_drm
        self.system_icd = system_icd
        self.lib_dirs = lib_dirs
        self.proc = proc
        self.journal = journal
        self.reports: Dict = {}
        self.native: Dict = {}

    def invalidate(self):
        # Replace rather than clear: a slow read already in flight must not refill the new cache.
        self.reports = {}
        self.native = {}

    @property
    def steam_root(self) -> Optional[str]:
        if self._steam_root is None:
            self._steam_root = steam.find_steam_root(self.home)
        return self._steam_root


def list_games(ctx: Context) -> List[Dict]:
    if not ctx.steam_root:
        return []
    out = []
    for g in steam.scan_games(ctx.steam_root):
        p = g.get("proton") or {}
        out.append({"appid": g["appid"], "name": g["name"], "proton": p.get("name") or None,
                    "has_prefix": bool(g.get("compatdata"))})
    return out


def resolve_package(ctx: Context, launch_options: str) -> Dict:
    """The package the panel describes: the plugin's own, else the one the launch options run, else one in the
    home folder."""
    own = ctx.paths.pkg_dir()
    if os.path.isfile(os.path.join(own, "xmx-stock.sh")):
        return {"dir": own, "managed": True}
    script = launchopts.find_xmx_script(launch_options)
    if script:
        d = os.path.dirname(os.path.expanduser(script)) if script.startswith("~") else os.path.dirname(script)
        if os.path.isfile(os.path.join(d, "xmx-stock.sh")):
            return {"dir": d, "managed": False, "from": "launch options"}
    found = package.find_packages(ctx.home)
    if found:
        return {"dir": found[-1], "managed": False, "from": "home folder"}
    return {"dir": None, "managed": False}


def xess_latest_check(files: Dict) -> Dict:
    v = gamefiles.oldest_version(files["dlls"], "libxess.dll")
    if files["anticheat"]:
        return {"allowed": False, "reason": "Game files may be protected by anti-cheat. Keeping the original XeSS.",
                "version": v}
    if not any(d["name"].lower() == "libxess.dll" for d in files["dlls"]):
        return {"allowed": False, "reason": "No replaceable XeSS version found.", "version": None}
    older = pe.older_than(v, XESS_LATEST_BELOW)
    if older is None:
        return {"allowed": False, "reason": "Couldn't identify the game's XeSS version.", "version": v}
    if not older:
        return {"allowed": False, "reason": "Already the newest XeSS (%s)." % v, "version": v}
    return {"allowed": True, "reason": "XeSS %s can replace version %s." % (XESS_LATEST_BELOW, v), "version": v}


def installed(ctx: Context, appid: int) -> Dict:
    if not ctx.steam_root:
        return {"found": False, "error": "Steam folder not found"}
    g = steam.find_game(ctx.steam_root, appid)
    if not g:
        st = state.load_game(ctx.paths, appid)
        missing = steam.missing_state(steam.libraries(ctx.steam_root), appid,
                                      [st.get("install_path"), st["settings"]["install_path"], st["settings"]["inject_dir"]])
        return {"found": False, "error": "library offline" if missing == "library offline" else "not installed in a Steam library"}
    return dict(g, found=True)


def _stamp(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def install_key(g):
    root = g["install_path"]
    return root, _stamp(root), _stamp(g["manifest"])


def game_report(ctx: Context, appid: int, launch_options: str, running: bool = False,
                compat_tool: Optional[str] = None, choice: Optional[Dict] = None, *, fresh=False) -> Dict:
    """Only the panel may reuse a snapshot. Writes and explicit diagnostics always inspect the files again."""
    appid = int(appid)
    launch_options = launch_options or ""
    rep: Dict = {"appid": appid, "launch_options": launch_options, "running": running, "home": ctx.home}
    reports, native = ctx.reports, ctx.native
    g = installed(ctx, appid)
    if not g["found"]:
        return dict(rep, **g)
    root_key = install_key(g)
    details = (choice or {}).get("details")
    if not fresh and not details:
        f = globalmode.Files(ctx.paths)
        key = (appid, launch_options, running, compat_tool, choice, root_key, _stamp(f.status), _stamp(f.config),
               _stamp(verify.run_path(ctx.paths, appid)), _stamp(verify.result_path(ctx.paths, appid)),
               _stamp(state.game_path(ctx.paths, appid)), _stamp(state.conf_path(ctx.paths, appid)),
               _stamp(ctx.paths.manifest))
        cached = reports.get(appid)
        if cached:
            old, expires, exe, stamp, snapshot = cached
            if old == key and expires > time.monotonic() and (not exe or _stamp(exe) == stamp):
                return copy.deepcopy(snapshot)
    _populate(ctx, rep, g, compat_tool, choice or {})
    files = rep["files"]
    if root_key[1] is not None and not any(a["name"] == "scan incomplete" for a in files["anticheat"]):
        native[appid] = (root_key, rep["has_xess"])
        selected = rep["injection"]["selected"]
        if not fresh and not details and (selected or files["dlls"]):
            exe = os.path.join(root_key[0], selected["dir"], selected["exe"]) if selected else None
            # Keep just the last selection. Do not accumulate launch strings for the whole library.
            reports.clear()
            reports[appid] = (key, time.monotonic() + REPORT_SECONDS, exe, _stamp(exe) if exe else None, copy.deepcopy(rep))
    return rep


def _populate(ctx, rep, g, compat_tool, choice):
    appid, launch_options = rep["appid"], rep["launch_options"]
    rep.update(found=True, name=g["name"], install_path=g["install_path"], compatdata=g["compatdata"])
    mapping = steam.compat_tool_mapping(ctx.steam_root)
    rep["proton"] = dict(g["proton"] or {}, configured=mapping.get(str(appid)) or mapping.get("0"))

    st = state.load_game(ctx.paths, appid)
    exes = []
    files = gamefiles.scan(g["install_path"], exes=exes)
    candidates = optiscaler.exe_candidates(g["install_path"], exes=exes)
    selected = selected_exe(g["install_path"], candidates, st["settings"], choice)
    folder = os.path.join(g["install_path"], selected["dir"]) if selected else None
    plan = optiscaler.plan_for(os.path.join(folder, selected["exe"]), appid) if selected else None
    found = plan.pop("found") if plan else {}
    names = {d["name"].lower() for d in files["dlls"]}
    if not names & gamefiles.FSR_INPUTS and selected:
        files["dlls"] += _exe_upscalers(selected, found)
    rep["files"] = files
    rep["fg"] = fg_route(files)
    rep["xess_latest"] = xess_latest_check(files)
    rep["xess_target"] = XESS_LATEST_BELOW

    rep.update(launch_setup(ctx, g, launch_options, compat_tool))

    xmx_script = launchopts.find_xmx_script(launch_options)
    rep["route"] = ("plugin" if launchopts.has_wrapper(launch_options) else
                    "manual" if xmx_script else "none")
    rep["manual_script"] = xmx_script
    p = launchopts.parse(launch_options)
    rep["options_problems"] = p.problems

    pdir = (rep["proton_files"] or {}).get("dir")
    rep["compat_tool"] = compat_tool
    if compat_tool and pdir:
        rep["proton"]["selected"] = {"tool": compat_tool, "dir": pdir, "name": os.path.basename(pdir)}
    rep["prefix_files"] = shims.prefix_state(g["compatdata"]) if g["compatdata"] else None

    rep["settings"] = st["settings"]
    rep["state_options"] = st.get("options")
    rep["pending_options"] = state.pending_options(st)
    rep["compat"] = st.get("compat")
    if rep["compat"]:
        rep["compat"]["previous_name"] = steam.tool_display_name(ctx.steam_root, rep["compat"]["previous"])
    rep["last_run"] = verify.last_run(appid, g["compatdata"], ctx.paths, ctx.journal if choice.get("details") else None)
    m = installer.Manifest(ctx.paths.manifest)
    injected = optiscaler.injected_dir(m, appid)
    rep["injection"] = {
        "tools": optiscaler.tools_state(ctx.paths),
        "candidates": candidates,
        "selected": selected,
        "plan": plan,
        "dir": injected,
        "optipatcher_listed": appid in optiscaler.OPTIPATCHER_GAMES,
        "other": optiscaler.foreign(os.path.realpath(folder), [a["path"] for a in m.scoped(optiscaler.scope(appid))])
        if folder else [],
        "log": optiscaler.log_summary(injected),
    }
    rep["has_fsr"], rep["dlss_evidence"] = upscaler_inputs(names, found)
    rep["has_dlss_fsr"] = "nvngx_dlss.dll" in names or rep["has_fsr"]
    rep["has_xess"] = bool(names & gamefiles.NATIVE)
    # Shadow of the Tomb Raider offers a DX12 switch. Imports alone also matched Silent Hill 2, which doesn't.
    rep["xess_needs_dx12"] = appid == 750920 and "libxess.dll" in names and "libxess_dx11.dll" not in names
    rep["launch_block"] = (launch_block(rep, state.read_conf(state.conf_path(ctx.paths, appid)))
                           if rep["route"] == "plugin" else None)
    rep["summary"] = summary(rep)


def launch_setup(ctx, g, launch_options, compat_tool=None):
    """Driver, session and Proton checks shared by the panel and the launch notice."""
    pkg = resolve_package(ctx, launch_options)
    pst = package.state(pkg["dir"])
    pst.update(managed=pkg["managed"], source=pkg.get("from"), pinned=package.PACKAGE["version"])
    rep = {"package": pst}
    gpu_ids = package.read_gpu_ids(os.path.join(pkg["dir"], "layer", "gpu-ids.txt")) if pkg["dir"] else None
    sess, sess_src = session.session_env(ctx.home, ctx.proc)
    drv = driver.detect(launch_options, sess, ctx.home, ctx.system_icd, ctx.lib_dirs, package_dir=pkg["dir"])
    the_gpu = gpu.intel_gpu(ctx.sys_drm)
    rep["gpu"] = the_gpu and {"card": the_gpu["card"], "device": "0x%04x" % the_gpu["device"],
                              "generation": (gpu_ids or {}).get(the_gpu["device"])}
    rep["driver"] = {"source": drv["source"], "icds": drv["icds"], "icd": drv["icd"], "mesa": drv["mesa"],
                     "icd_info": drv["icd_info"], "intel_icds": drv["intel_icds"],
                     "session_source": sess_src,
                     "session_layer": "VK_LAYER_XESS_xmx" in sess.get("VK_LOADER_LAYERS_ENABLE", "")}
    rep["support"] = driver.layer_support(drv, the_gpu, gpu_ids)
    rep["global"] = globalmode.status(globalmode.Files(ctx.paths), sess if sess_src == "Steam's environment" else None)
    pdir = steam.tool_dir(ctx.steam_root, compat_tool) if compat_tool else (g["proton"] or {}).get("dir")
    rep["proton_files"] = shims.proton_state(pdir, pkg["dir"]) if pdir and os.path.isdir(pdir) else None
    rep["proton_hides_intel"] = bool(pdir and os.path.isdir(pdir) and shims.dxvk_hides_intel(pdir))
    return rep


def upscaler_inputs(names, found):
    fsr = bool(names & gamefiles.FSR_INPUTS or found.get("ffx_fsr2") or found.get("ffx_fsr3"))
    return fsr, "nvngx_dlss.dll" in names or bool(found.get("ngx"))


def selected_exe(root, candidates, settings, choice):
    if "exe_dir" in choice or "exe" in choice:
        return next((c for c in candidates if c["dir"] == choice.get("exe_dir") and c["exe"] == choice.get("exe")
                     and c["stamp"] == choice.get("stamp", c["stamp"])), None)
    if settings["inject"]:
        # Older records saved only the absolute folder.
        return next((c for c in candidates if os.path.realpath(os.path.join(root, c["dir"])) == settings["inject_dir"]
                     and (not settings["inject_exe"] or c["exe"] == settings["inject_exe"])), None)
    return candidates[0] if candidates else None


def fg_route(files: Dict) -> Dict:
    """The frame generation XeSS-FG can run in (xess-xmx-linux, docs/frame-generation.md): the game's own XeSS-FG,
    or the game's FSR 3.1+ frame generation through the package's FidelityFX DLLs (FSR=xess). FSR 3.1.0 to 3.1.3
    ships one amd_fidelityfx_dx12.dll, which needs AMD's loader next to them (single)."""
    names = {d["name"].lower() for d in files["dlls"] if not d.get("in_exe")}
    if "libxess_fg.dll" in names:
        return {"route": "xess", "text": "The game's own XeSS frame generation: switch it on in its menu"}
    single = "amd_fidelityfx_dx12.dll" in names and "amd_fidelityfx_loader_dx12.dll" not in names
    if single or "amd_fidelityfx_framegeneration_dx12.dll" in names:
        return {"route": "fsr", "single": single,
                "text": "XeSS-FG in place of the game's FSR frame generation: choose FSR and frame generation in "
                        "its menu (FSR upscaling runs on XeSS)"}
    return {"route": None, "text": "No frame generation XeSS-FG can take over (no XeSS-FG, no FSR 3.1 frame "
                                   "generation)"}


def _exe_upscalers(c: Dict, found: Dict) -> List[Dict]:
    """FSR 2/3 inside the game's executable (no FSR library in the folder; The Callisto Protocol), listed with the
    libraries so that the panel shows it and offers XeSS in its place."""
    out = []
    for k, label in (("ffx_fsr2", "FSR 2"), ("ffx_fsr3", "FSR 3")):
        if found.get(k):
            out.append({"family": "fsr", "name": "%s in %s" % (label, c["exe"]), "what": label + ", in the executable",
                        "path": os.path.join(c["dir"], c["exe"]), "version": None, "product_version": None,
                        "in_exe": True})
    return out


DX12_HINT = "This game's XeSS works in DirectX 12 only: if its XeSS option is greyed out, choose DirectX 12 in its " \
            "settings"


def launch_block(rep: Dict, conf: Dict) -> Optional[Dict]:
    """Predict a refusal only for settings the installed launch helper would actually enforce."""
    inject, fsr = conf.get("INJECT") == "1", conf.get("FSR") == "xess"
    fg, xmx = conf.get("XESS_FG"), conf.get("XMX") == "1"
    if (inject or fsr) and rep["files"]["anticheat"]:
        return {"reason": "Game files may be protected.", "tip": "Switch off the replacement."}
    if inject and (fg or fsr):
        return {"reason": "Two XeSS overrides conflict.", "tip": "Turn off the frame generation override."}
    if conf.get("REQUIRE_XMX") != "1" or not (inject or fsr or fg or xmx):
        return None
    g = rep["global"]
    if not g["active"] and not xmx:
        if not g["config"]["enabled"]:
            return {"reason": "XMX is off.", "tip": "Switch on XMX for every game."}
        if (g.get("check") or {}).get("ok") is False:
            return {"reason": "XMX could not start.", "tip": "See Advanced → Details."}
        return {"reason": "XMX is not active yet.", "tip": "Restart Game Mode.", "action": "restart"}
    pkg = conf.get("PKG", "")
    files = {"layer/libVkLayer_xess_xmx.so", "layer/VkLayer_xess_xmx.json", "tools/cm-compile.sh"}
    installed = rep["package"] if rep["package"]["dir"] == pkg else package.state(pkg or None)
    if (not os.path.isabs(pkg) or files.intersection(installed["missing"]) or not installed["compiler"]
            or (not g["active"] and (not installed["present"] or not os.access(os.path.join(pkg, "xmx-stock.sh"), os.X_OK)))):
        return {"reason": "XMX setup files are missing.", "tip": "Set up XMX again in Advanced."}
    if rep["proton_hides_intel"]:
        return {"reason": "Proton hides the Intel GPU.", "tip": "Use Proton Experimental.", "action": "experimental"}
    proton = rep["proton_files"]
    if proton and proton["igdext"] == "stock":
        return {"reason": "Proton needs XMX setup again.", "tip": "See Advanced → Details."}
    folder = conf.get("INJECT_DIR")
    if inject and (not folder or not all(os.path.isfile(os.path.join(folder, f)) for f in ("dxgi.dll", "OptiScaler.ini"))):
        return {"reason": "Game setup files are missing.", "tip": "Switch XeSS in place of DLSS/FSR off and on again."}
    return None


def summary(rep: Dict) -> Dict:
    """The one status line of the panel's main view: ready, active in the last run, or why not."""
    g, s, sup, lr = rep["global"], rep["settings"], rep["support"], rep["last_run"]
    block = rep.get("launch_block")
    if block:
        return {"state": "blocked", "text": "Won't start: {reason} {tip}".format(**block)}
    chk = g.get("check") or {}
    if g["config"]["enabled"] and chk.get("ok") is False:
        return {"state": "blocked", "text": "XMX could not start. See Advanced → Details."}
    if not g["active"] and not s.get("xmx"):
        if g["config"]["enabled"]:
            return {"state": "blocked", "text": "Restart Game Mode to switch XMX on"}
        return {"state": "blocked", "text": "XMX is off. Switch on XMX for every game."}
    if sup.get("ok") is False:
        return {"state": "blocked", "text": "This graphics setup doesn't support XMX. See Advanced → Details."}
    if rep.get("proton_hides_intel") and (rep["has_xess"] or s.get("inject") or rep["has_dlss_fsr"]):
        return {"state": "blocked", "text": PROTON_HIDES}
    if any(s.get(k) for k in ("xmx", "inject", "fg", "fsr_xess", "overlay")) and rep.get("route") != "plugin":
        return {"state": "unverified", "text": "Plugin files missing from this game's launch options."}
    if not rep["has_xess"] and not s.get("inject") and not s.get("fsr_xess") and not s.get("fg"):
        return {"state": "none", "text": "This game has no XeSS" +
                (": switch on XeSS in place of DLSS/FSR" if rep["has_dlss_fsr"] and not rep["files"]["anticheat"]
                 else "")}
    if sup.get("ok") is not True:
        return {"state": "unverified", "text": "XMX support not verified. See Advanced → Details."}
    proton = rep.get("proton_files")
    if not proton:
        return {"state": "unverified", "text": "The selected Proton is not installed" if rep.get("compat_tool") else
                "Not verified yet: start the game once with Proton."}
    if proton["igdext"] != "shim":
        return {"state": "unverified", "text": "%s needs XMX setup again." % proton["name"]}
    st = lr.get("status")
    last = {
        "no_canary": ("unverified", "XMX was not verified in the last run."),
        "compile_failed": ("failed", "XeSS ran without XMX (slower) in the last run."),
        "refused": ("failed", "The game didn't start last time. See Advanced → Details."),
        "unchanged": ("unverified", "The game started without the plugin last time."),
        "dlss_hidden": ("unverified", "DLSS may be hidden. Try GPU spoofing in Advanced."),
        "not_used": ("unverified", "XeSS was not used. Choose DLSS or FSR in the game's menu."),
    }
    if st in last:
        status, text = last[st]
        return {"state": status, "text": text}
    # the XMX check (the layer answers XeSS's self-test) passes when XeSS loads, also in a run that never
    # upscales with it (Shadow of the Tomb Raider in DX11, 2026-12-21)
    if st == "xmx":
        log = rep.get("injection", {}).get("log", {})
        used = lr.get("used")
        if used is None and s.get("inject") and lr.get("start"):
            used = log.get("upscaler") and log.get("mtime", 0) >= lr["start"]
        out = {"state": "active", "text": "XeSS ran on Intel's XMX units in the last run." if used else
               "XMX was available to XeSS in the last run."}
    elif g["active"] and rep["has_xess"] and not s.get("inject") and not s.get("fsr_xess"):
        out = {"state": "unverified", "text": "Not verified yet: start the game once."}
    else:
        out = {"state": "ready", "text": "XeSS on XMX: ready"}
    if rep.get("xess_needs_dx12") and not s.get("inject"):
        out["hint"] = DX12_HINT
    return out
