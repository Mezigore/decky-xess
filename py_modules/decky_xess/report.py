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
                 proc: str = "/proc", journal: Optional[Callable[[float], List[str]]] = None,
                 os_release: str = "/etc/os-release"):
        self.home = home
        self.os_release = os_release
        self.paths = paths or package.Paths(home)
        self._steam_root = steam_root
        self.sys_drm = sys_drm
        self.system_icd = system_icd
        self.lib_dirs = lib_dirs
        self.proc = proc
        self.journal = journal
        self.reports: Dict = {}
        self.native: Dict = {}
        self.cards: Dict = {}

    def invalidate(self):
        # Replace rather than clear: a slow read already in flight must not refill the new cache.
        self.reports = {}
        self.native = {}
        self.cards = {}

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
    own = package.installed_dir(ctx.paths)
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
    reports, native, cards = ctx.reports, ctx.native, ctx.cards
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
        cards[appid] = (_card_key(ctx, g, _global_sig(rep["global"])), copy.deepcopy(rep["card"]))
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
        rep["compat"]["set_name"] = steam.tool_display_name(ctx.steam_root, rep["compat"].get("set") or "")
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
        "other": optiscaler.foreign(os.path.realpath(folder), [a["path"] for a in m.scoped(optiscaler.scope(appid))],
                                    bool(plan and plan["dx11"])) if folder else [],
        "bridge": bool(injected and os.path.isfile(os.path.join(injected, optiscaler.BRIDGE))),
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
    rep["card"] = card(rep)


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
FALLBACK_STEP = "Switch XeSS in place of DLSS/FSR off and on to reinstall."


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
    if st == "fallback":
        reason = (lr.get("fallback") or {}).get("reason")
        # the injection this run lacked the bridge; switching XeSS in place of DLSS/FSR off and on adds it
        if reason == "bridge" and not (s.get("inject") and rep.get("injection", {}).get("bridge")):
            return {"state": "failed", "text": FALLBACK_STEP}
        if reason != "bridge":
            return {"state": "failed", "text": "XeSS didn't start. See Diagnostics."}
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


# --- one game at a glance: the Quick Access header's value line and the Games tab's cards ---

CHIPS = {"verified": "VERIFIED", "ready": "READY", "unverified": "NOT VERIFIED", "failed": "FAILED",
         "wont_start": "WON'T START", "off": "OFF", "none": "NO XESS PATH"}


def _short(version: Optional[str], parts: int = 3) -> str:
    return ".".join(version.split(".")[:parts]) if version else ""


def _distinct(version: str, other: Optional[str]) -> str:
    """The short form, or all four parts when the short forms of the two versions are the same."""
    return version if other and _short(version) == _short(other) else _short(version)


def _change(old: str, new: str) -> str:
    """"2.0.1 → 2.0.2"; "2.0.2.50 → 2.0.2.68" when the short forms would read the same."""
    return "%s → %s" % (_distinct(old, new), _distinct(new, old))


def _newest(versions: List[str]) -> Optional[str]:
    def key(v):
        return [int(x) if x.isdigit() else 0 for x in v.split(".")]
    return max(versions, key=key) if versions else None


def card_inputs(rep: Dict) -> Dict:
    """xess: the game's own XeSS version ("unknown" when unread), dlss: DLSS in the folder or the executable,
    fsr: the newest FSR upscaler version ("3.1", "2.2"; True when unread), fg: the frame generation route."""
    dlls = rep["files"]["dlls"]
    xess = None
    if rep["has_xess"]:
        xess = _short(_newest([d["version"] for d in dlls if d["name"].lower() in gamefiles.NATIVE and d.get("version")]))
        xess = xess or "unknown"
    fsr = False
    if rep["has_fsr"]:
        found = [d for d in dlls if d["family"] == "fsr" and (d["name"].lower() in gamefiles.FSR_INPUTS or d.get("in_exe"))]
        fsr = _short(_newest([d["version"] for d in found if d.get("version")]), 2)
        if not fsr:
            # "FSR 2, in the executable"
            major = next((d["what"].split(",")[0][4:] for d in found if d.get("in_exe")), "")
            fsr = major if major.isdigit() else True
    return {"xess": xess, "dlss": bool(rep.get("dlss_evidence")), "fsr": fsr, "fg": rep["fg"]["route"]}


def _input_label(inputs: Dict) -> Optional[str]:
    if inputs["dlss"] and inputs["fsr"]:
        return "DLSS/FSR"
    return "DLSS" if inputs["dlss"] else "FSR" if inputs["fsr"] else None


def path_text(rep: Dict, inputs: Dict) -> str:
    """The upscaler path in effect, naming only the inputs the game has: "DLSS → XeSS 2.0.2",
    "Own XeSS 2.0.1 → 2.0.2 · Automatic", "FSR 3.1 → XeSS-FG 2×", "No XeSS, DLSS or FSR"."""
    s, g = rep["settings"], rep["global"]
    target = _short(rep.get("xess_target"))
    if s.get("fsr_xess"):
        return "FSR → XeSS %s" % target
    if s.get("inject"):
        tools = (rep.get("injection") or {}).get("tools") or {}
        return "%s → XeSS %s" % (_input_label(inputs) or "DLSS/FSR", _short(tools.get("libxess")) or target)
    if rep["has_xess"]:
        latest = rep.get("xess_latest") or {}
        full = latest.get("version")
        auto = latest.get("allowed") and ((g["active"] and g["config"].get("xess_latest", True)) or
                                          (s.get("xmx") and s.get("xess_latest")))
        if full and auto:
            return "Own XeSS %s · Automatic" % _change(full, rep["xess_target"]) \
                if full != rep["xess_target"] else "Own XeSS %s" % full
        own = (_distinct(full, rep.get("xess_target")) if full else "") or \
            (inputs["xess"] if inputs["xess"] != "unknown" else "")
        return "Own XeSS" + (" " + own if own else "")
    fg = s.get("fg")
    if fg and inputs["fg"] == "fsr":
        version = inputs["fsr"] if isinstance(inputs["fsr"], str) else ""
        return "FSR%s → XeSS-FG %d×" % (" " + version if version else "", fg)
    if fg and inputs["fg"] == "xess":
        return "XeSS-FG %d×" % fg
    if any(a["name"] == "scan incomplete" for a in rep["files"]["anticheat"]):
        return "Game scan incomplete"
    label = _input_label(inputs)
    return "%s available" % label if label else "No XeSS, DLSS or FSR"


def card_state(rep: Dict) -> str:
    s, g = rep["settings"], rep["global"]
    if rep.get("launch_block"):
        return "wont_start"
    if not rep["has_xess"] and not any(s.get(k) for k in ("inject", "fsr_xess", "fg")) and \
            (not rep["has_dlss_fsr"] or rep["files"]["anticheat"]):
        return "none"
    if not g["active"] and not s.get("xmx"):
        return "off"
    state_ = rep["summary"]["state"]
    if state_ == "none":
        return "off"   # XeSS in place of DLSS/FSR is off
    return {"active": "verified", "ready": "ready", "failed": "failed"}.get(state_, "unverified")


def card_facts(rep: Dict) -> List[str]:
    s, g = rep["settings"], rep["global"]
    facts = []
    fallback = (rep.get("last_run") or {}).get("fallback")
    if fallback and rep["last_run"].get("status") == "fallback" and (rep.get("summary") or {}).get("state") == "failed":
        facts.append("%s ran, not XeSS" % fallback["label"])
    anticheat = rep["files"]["anticheat"]
    if anticheat:
        facts.append("Scan incomplete" if any(a["name"] == "scan incomplete" for a in anticheat) else "Anti-cheat")
    if rep.get("xess_needs_dx12"):
        facts.append("DX12 only")
    if (rep.get("compat") or {}).get("set_name"):
        facts.append(rep["compat"]["set_name"])
    if s.get("fg"):
        facts.append("Frame generation %d×" % s["fg"])
    if s.get("overlay"):
        facts.append("Overlay on")
    if s.get("xmx") and not g["active"]:
        facts.append("XMX for this game")
    if rep.get("pending_options"):
        facts.append("Launch options pending")
    return facts


def card(rep: Dict) -> Dict:
    inputs = card_inputs(rep)
    state_ = card_state(rep)
    return {"appid": rep["appid"], "state": state_, "chip": CHIPS[state_], "path": path_text(rep, inputs),
            "facts": card_facts(rep), "inputs": inputs}


def _global_sig(g: Dict) -> tuple:
    return (g["active"], g["restart_needed"], g["config"]["enabled"], g["config"].get("xess_latest", True),
            (g.get("check") or {}).get("ok"))


def _session_global(ctx: Context) -> Dict:
    sess, src = session.session_env(ctx.home, ctx.proc)
    return globalmode.status(globalmode.Files(ctx.paths), sess if src == "Steam's environment" else None)


def _card_key(ctx: Context, g: Dict, sig: tuple) -> tuple:
    """Every file a card depends on, by its time stamp only: checking a key never scans the game's folder."""
    f = globalmode.Files(ctx.paths)
    appid = g["appid"]
    return (install_key(g), sig, _stamp(f.status), _stamp(f.config), _stamp(verify.run_path(ctx.paths, appid)),
            _stamp(verify.result_path(ctx.paths, appid)), _stamp(state.game_path(ctx.paths, appid)),
            _stamp(state.conf_path(ctx.paths, appid)), _stamp(ctx.paths.manifest))


def _cached_card(ctx: Context, g: Dict, sig: tuple) -> Optional[Dict]:
    cached = ctx.cards.get(g["appid"])
    if cached and cached[0] == _card_key(ctx, g, sig):
        return copy.deepcopy(cached[1])
    return None


def game_card(ctx: Context, appid: int, launch_options: Optional[str] = None,
              compat_tool: Optional[str] = None) -> Dict:
    """One game's card, from the panel's last report when it is still valid, else from a report (one folder scan).
    Without launch options from Steam, the ones the plugin last confirmed stand in for them."""
    if type(appid) is not int:
        raise ValueError("Invalid Steam app ID")
    g = installed(ctx, appid)
    if not g["found"]:
        return {"appid": appid, "error": g["error"]}
    if launch_options is None:
        cached = _cached_card(ctx, g, _global_sig(_session_global(ctx)))
        if cached:
            return cached
        launch_options = (state.load_game(ctx.paths, appid).get("options") or {}).get("applied") or ""
    rep = game_report(ctx, appid, launch_options, False, compat_tool)
    return rep["card"] if rep.get("found") else {"appid": appid, "error": rep.get("error") or "game not found"}


def games_overview(ctx: Context) -> List[Dict]:
    """Every installed game for the Games tab, from Steam's manifests and the plugin's own files only (no game
    folder is read): the last game played first, then games the plugin knows, then by name."""
    if not ctx.steam_root:
        return []
    plugin = state.load_plugin_settings(ctx.paths)
    known = set(state.game_ids(ctx.paths))
    sig = _global_sig(_session_global(ctx))
    root = os.path.realpath(ctx.steam_root)
    out = []
    for g in steam.scan_games(ctx.steam_root):
        appid = g["appid"]
        st = None
        if appid in known:
            try:
                st = state.load_game(ctx.paths, appid)
            except ValueError:
                st = None
        s = st["settings"] if st else state.DEFAULT_SETTINGS
        saved = verify.saved_result(ctx.paths, appid)
        out.append({
            "appid": appid, "name": g["name"],
            "library": "internal" if os.path.realpath(g["library"]) == root else "external",
            "plugin": {"xmx": bool(s["xmx"]), "inject": bool(s["inject"]), "fg": int(s["fg"] or 0),
                       "fsr_xess": bool(s["fsr_xess"]), "overlay": bool(s["overlay"])},
            "compat_record": bool(st and st.get("compat")),
            "last": {"status": saved["status"], "time": saved["time"]} if saved.get("status") else None,
            "last_played": appid == plugin.get("last_played"),
            "card": _cached_card(ctx, g, sig),
        })

    def known_to_plugin(e):
        p = e["plugin"]
        return any(p.values()) or e["compat_record"] or e["last"] is not None
    out.sort(key=lambda e: (not e["last_played"], not known_to_plugin(e), e["name"].lower()))
    return out
