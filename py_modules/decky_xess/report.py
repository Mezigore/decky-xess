"""Everything the panel shows about one game, as plain data."""

import os
from typing import Callable, Dict, List, Optional

from . import driver, gamefiles, globalmode, gpu, installer, launchopts, optiscaler, package, pe, session, shims, state, \
    steam, verify

XESS_LATEST_BELOW = "2.0.2.68"
PROTON_HIDES = ("this game's Proton reports the Intel GPU as AMD whenever XeSS loads (its DXVK): XeSS runs on DP4a. "
                "Use Proton Experimental for this game")   # xess-xmx-linux swaps in the SDK's XeSS for a game's older than this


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
        return {"allowed": False, "reason": "anti-cheat found (%s)" % ", ".join(a["name"] for a in files["anticheat"]),
                "version": v}
    if not any(d["name"].lower() == "libxess.dll" for d in files["dlls"]):
        return {"allowed": False, "reason": "the game has no libxess.dll", "version": None}
    older = pe.older_than(v, XESS_LATEST_BELOW)
    if older is None:
        return {"allowed": False, "reason": "version of the game's libxess.dll unknown", "version": v}
    if not older:
        return {"allowed": False, "reason": "the game's XeSS %s is %s or newer" % (v, XESS_LATEST_BELOW), "version": v}
    return {"allowed": True, "reason": "the game's XeSS %s is older than %s" % (v, XESS_LATEST_BELOW), "version": v}


def game_report(ctx: Context, appid: int, launch_options: str, running: bool = False,
                compat_tool: Optional[str] = None) -> Dict:
    """compat_tool: the compatibility tool Steam has set for the game now (the frontend reads it); it decides the
    Proton checks before the game has run with it (config_info names the Proton of the last run)."""
    appid = int(appid)
    launch_options = launch_options or ""
    rep: Dict = {"appid": appid, "launch_options": launch_options, "running": running, "home": ctx.home}
    if not ctx.steam_root:
        rep.update(found=False, error="Steam folder not found")
        return rep
    g = steam.find_game(ctx.steam_root, appid)
    if not g:
        st = state.load_game(ctx.paths, appid)
        missing = steam.missing_state(steam.libraries(ctx.steam_root), appid,
                                      [st.get("install_path"), st["settings"]["install_path"], st["settings"]["inject_dir"]])
        rep.update(found=False, error="library offline" if missing == "library offline" else "not installed in a Steam library")
        return rep
    rep.update(found=True, name=g["name"], install_path=g["install_path"], compatdata=g["compatdata"])
    mapping = steam.compat_tool_mapping(ctx.steam_root)
    rep["proton"] = dict(g["proton"] or {}, configured=mapping.get(str(appid)) or mapping.get("0"))

    files = gamefiles.scan(g["install_path"])
    if not any(d["family"] == "fsr" for d in files["dlls"]):
        files["dlls"] += _exe_upscalers(g["install_path"])
    rep["files"] = files
    rep["fg"] = fg_route(files)
    rep["xess_latest"] = xess_latest_check(files)

    pkg = resolve_package(ctx, launch_options)
    pst = package.state(pkg["dir"])
    pst.update(managed=pkg["managed"], source=pkg.get("from"), pinned=package.PACKAGE["version"])
    rep["package"] = pst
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

    xmx_script = launchopts.find_xmx_script(launch_options)
    rep["route"] = ("plugin" if launchopts.has_wrapper(launch_options) else
                    "manual" if xmx_script else "none")
    rep["manual_script"] = xmx_script
    p = launchopts.parse(launch_options)
    rep["options_problems"] = p.problems

    pdir = steam.tool_dir(ctx.steam_root, compat_tool) if compat_tool else (g["proton"] or {}).get("dir")
    rep["compat_tool"] = compat_tool
    if compat_tool and pdir:
        rep["proton"]["selected"] = {"tool": compat_tool, "dir": pdir, "name": os.path.basename(pdir)}
    rep["proton_files"] = shims.proton_state(pdir, pkg["dir"]) if pdir and os.path.isdir(pdir) else None
    rep["proton_hides_intel"] = bool(pdir and os.path.isdir(pdir) and shims.dxvk_hides_intel(pdir))
    rep["prefix_files"] = shims.prefix_state(g["compatdata"]) if g["compatdata"] else None

    st = state.load_game(ctx.paths, appid)
    rep["settings"] = st["settings"]
    rep["state_options"] = st.get("options")
    rep["pending_options"] = state.pending_options(st)
    rep["compat"] = st.get("compat")
    rep["last_run"] = verify.last_run(appid, g["compatdata"], ctx.paths, ctx.journal)
    rep["global"] = globalmode.status(globalmode.Files(ctx.paths), sess if sess_src == "Steam's environment" else None)
    m = installer.Manifest(ctx.paths.manifest)
    injected = optiscaler.injected_dir(m, appid)
    rep["injection"] = {
        "tools": optiscaler.tools_state(ctx.paths),
        "candidates": optiscaler.exe_candidates(g["install_path"])[:6],
        "plan": _plan(g["install_path"], appid),
        "dir": injected,
        "optipatcher_listed": appid in optiscaler.OPTIPATCHER_GAMES,
        "other": optiscaler.foreign(injected, [a["path"] for a in m.scoped(optiscaler.scope(appid))])
        if injected else [],
        "log": optiscaler.log_summary(injected),
    }
    fams = {d["family"] for d in files["dlls"]}
    rep["has_dlss_fsr"] = bool(fams & {"dlss", "fsr"})
    rep["has_xess"] = "xess" in fams
    rep["xess_needs_dx12"] = _xess_needs_dx12(g["install_path"], files)
    rep["summary"] = summary(rep)
    return rep


def _plan(install_path: str, appid: int) -> Optional[Dict]:
    c = optiscaler.exe_candidates(install_path)[:1]
    if not c:
        return None
    p = optiscaler.plan_for(os.path.join(install_path, c[0]["dir"], c[0]["exe"]), appid)
    p.pop("found", None)
    return p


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


def _exe_upscalers(install_path: str) -> List[Dict]:
    """FSR 2/3 inside the game's executable (no FSR library in the folder; The Callisto Protocol), listed with the
    libraries so that the panel shows it and offers XeSS in its place."""
    c = optiscaler.exe_candidates(install_path)[:1]
    if not c:
        return []
    found = optiscaler.scan_exe(os.path.join(install_path, c[0]["dir"], c[0]["exe"]))
    out = []
    for k, label in (("ffx_fsr2", "FSR 2"), ("ffx_fsr3", "FSR 3")):
        if found.get(k):
            out.append({"family": "fsr", "name": "%s in %s" % (label, c[0]["exe"]), "what": label + ", in the executable",
                        "path": os.path.join(c[0]["dir"], c[0]["exe"]), "version": None, "product_version": None,
                        "in_exe": True})
    return out


def _xess_needs_dx12(install_path: str, files: Dict) -> bool:
    """The game ships XeSS for DX12 only (libxess.dll, no libxess_dx11.dll) but its executable can also run
    DX11: its XeSS option is greyed out in DX11 (Shadow of the Tomb Raider starts in DX11 on this GPU)."""
    names = {d["name"].lower() for d in files["dlls"]}
    if "libxess.dll" not in names or "libxess_dx11.dll" in names:
        return False
    c = optiscaler.exe_candidates(install_path)[:1]
    if not c:
        return False
    found = optiscaler.scan_exe(os.path.join(install_path, c[0]["dir"], c[0]["exe"]))
    return found["d3d11"] and found["d3d12"]


DX12_HINT = "This game's XeSS works in DirectX 12 only: if its XeSS option is greyed out, choose DirectX 12 in its " \
            "settings"


def summary(rep: Dict) -> Dict:
    """The one status line of the panel's main view: ready, active in the last run, or why not."""
    g, s, sup, lr = rep["global"], rep["settings"], rep["support"], rep["last_run"]
    chk = g.get("check") or {}
    if g["config"]["enabled"] and chk.get("ok") is False:
        return {"state": "blocked", "text": "XMX is off in this session: %s" % chk.get("reason")}
    if not g["active"] and not s.get("xmx"):
        if g["config"]["enabled"]:
            return {"state": "blocked", "text": "Restart Game Mode to switch XMX on"}
        return {"state": "blocked", "text": "XMX is off: XeSS runs on DP4a"}
    if sup.get("ok") is False:
        return {"state": "blocked", "text": sup["reason"]}
    if rep.get("proton_hides_intel") and (rep["has_xess"] or s.get("inject") or rep["has_dlss_fsr"]):
        return {"state": "blocked", "text": PROTON_HIDES}
    if any(s.get(k) for k in ("xmx", "inject", "fg", "fsr_xess", "overlay")) and rep.get("route") != "plugin":
        return {"state": "unverified", "text": "The decky-xess wrapper is missing from the launch options"}
    if not rep["has_xess"] and not s.get("inject") and not s.get("fsr_xess") and not s.get("fg"):
        return {"state": "none", "text": "This game has no XeSS" +
                (": switch on XeSS in place of DLSS/FSR" if rep["has_dlss_fsr"] and not rep["files"]["anticheat"]
                 else "")}
    if sup.get("ok") is not True:
        return {"state": "unverified", "text": sup.get("reason") or "Layer support is unknown"}
    proton = rep.get("proton_files")
    if not proton:
        return {"state": "unverified", "text": "The selected Proton is not installed" if rep.get("compat_tool") else
                "XeSS on XMX not verified yet: start the game once with Proton"}
    if proton["igdext"] != "shim":
        return {"state": "unverified", "text": "The XeSS shim is missing from %s" % proton["name"]}
    st = lr.get("status")
    if st in ("no_canary", "compile_failed", "refused", "dlss_hidden"):
        return {"state": "failed", "text": "Last run: " + lr["text"]}
    if st in ("not_used", "unchanged"):
        return {"state": "unverified", "text": "Last run: " + lr["text"]}
    # the XMX check (the layer answers XeSS's self-test) passes when XeSS loads, also in a run that never
    # upscales with it (Shadow of the Tomb Raider in DX11, 2026-12-21)
    if st == "xmx":
        out = {"state": "active", "text": "XeSS on XMX: the last run passed the XMX check"}
    elif g["active"] and rep["has_xess"] and not s.get("inject") and not s.get("fsr_xess"):
        out = {"state": "unverified", "text": "XeSS on XMX not verified yet: start the game once"}
    else:
        out = {"state": "ready", "text": "XeSS on XMX: ready"}
    if rep.get("xess_needs_dx12") and not s.get("inject"):
        out["hint"] = DX12_HINT
    return out
