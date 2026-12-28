"""The five checks of a game (driver, XMX, Proton, upscaler, last run), the one that leads, and its short form.

The first four check the current setup; the fifth reports the last completed run (or the run in progress). Every
row has a mark (pass, fail, neutral, pending), the player's sentence, at most one evidence line and at most one
action ID (the frontend maps it to a label and a flow). The panel's report, the Games tab's cards and the notice
after a run all come from here. Pure functions over the report's facts (report._populate) and the run record.

"{hangTime}" and "{endTime}" stay in the text: the frontend writes them in the player's local time."""

from typing import Dict, List, Optional, Tuple

CHECK_IDS = ("driver", "xmx", "proton", "upscaler", "run")
SETUP_IDS = CHECK_IDS[:4]
DRIVER_IDS = ("system", "stable", "main")
DRIVER_NAMES = {"system": "System", "stable": "Stable", "main": "Mesa main", "custom": "Custom"}
COMPONENTS = {"package": "xess-xmx-linux", "igc": "Intel compiler", "sdk": "XeSS SDK", "optiscaler": "OptiScaler",
              "optipatcher": "OptiPatcher", "bridge": "DirectX 11 bridge", "ffx": "FidelityFX loader"}
REASONS = {"bridge": "DirectX 11 bridge missing.", "bridge_failed": "DirectX 11 bridge didn't load.",
           "libxess": "XeSS library didn't load.", "init": "XeSS didn't start."}
DRIVER_CHANGED = "Driver changed. Run again to check."
SETUP_CHANGED = "Setup changed. Run again to check."


def _row(id_: str, state: str, text: str, action: Optional[str] = None, compact: Optional[str] = None,
         detail: Optional[str] = None, **extra) -> Dict:
    return dict({"id": id_, "state": state, "text": text, "detail": detail, "action": action,
                 "compact": compact or text.rstrip(".")}, **extra)


def mesa_short(version: Optional[str]) -> Optional[str]:
    """"26.3.2" as it is; a development build without its patch level: "27.0.0-devel" -> "27.0-devel"."""
    if not version:
        return None
    base, dash, tail = version.partition("-")
    if dash:
        parts = base.split(".")
        return "%s-%s" % (".".join(parts[:2]), tail)
    return version


def driver_name(d: Optional[Dict]) -> str:
    """"System 26.3.2", "Stable 26.3.3", "Mesa main 27.0-devel", "Custom"."""
    if not d:
        return "The driver"
    short = mesa_short(d.get("mesa"))
    return DRIVER_NAMES.get(d.get("id"), "Custom") + (" " + short if short else "")


def proton_name(name: Optional[str]) -> str:
    if not name:
        return "Proton"
    return "Proton Experimental" if name.replace(" ", "").lower() in ("proton-experimental", "protonexperimental") \
        else name


def input_label(inputs: Dict) -> Optional[str]:
    if inputs.get("dlss") and inputs.get("fsr"):
        return "DLSS or FSR"
    return "DLSS" if inputs.get("dlss") else "FSR" if inputs.get("fsr") else None


def _option(rep: Dict, id_: str) -> Dict:
    for o in rep["driver_state"]["choices"]:
        if o["id"] == id_:
            return o
    return {"id": id_, "available": False, "xmx": None, "mesa": None}


# --- Driver ----------------------------------------------------------------------------------------------------------

def _default_failed(rep: Dict) -> bool:
    """The session's last start with the saved default failed its check and fell back to another driver."""
    g, ds = rep["global"], rep["driver_state"]
    d = ds["defaults"]
    chk = g.get("check") or {}
    return bool(chk.get("ok") is False and d.get("saved") and d.get("active") and
                d["active"].get("id") != d.get("selected"))


def driver_row(rep: Dict) -> Dict:
    ds = rep["driver_state"]
    pend = rep.get("pending_options")
    if pend and pend.get("owner") == "driver":
        return _row("driver", "pending", "Steam hasn't confirmed the driver change.", "retry_options",
                    "Driver change not confirmed")
    if ds["unread"]:
        return _row("driver", "neutral", "Steam didn't return the launch options.", "refresh",
                    "Couldn't read launch options")
    if ds["owner"] == "unknown":
        return _row("driver", "fail", "The driver in launch options is unclear.", "review_options",
                    "Driver in launch options unclear")
    if rep.get("recorded_options") and ds["owner"] == "steam":
        # a library card from the options the plugin last confirmed: a hand-made choice may have changed since
        return _row("driver", "neutral", "Driver set in Steam.", None, "Driver set in Steam", info=True)
    eff = ds["effective"]
    pinned = ds["owner"] in ("plugin", "steam")
    if pinned and ds["selected"] in DRIVER_IDS and not _option(rep, ds["selected"])["available"]:
        name = DRIVER_NAMES[ds["selected"]]
        return _row("driver", "fail", "%s is missing." % name, "drivers", "%s is missing" % name)
    name = driver_name(eff)
    sup, the_gpu = rep.get("support") or {}, rep.get("gpu")
    reason = sup.get("reason") or ""
    if the_gpu is None or (sup.get("ok") is False and ("not in the layer's list" in reason or
                                                         reason == "no Intel GPU found")):
        return _row("driver", "fail", "No supported Intel GPU found.", "diagnostics", "No supported Intel GPU")
    if sup.get("ok") is False:
        if "missing" in reason or "no Intel driver" in reason:
            return _row("driver", "fail", "%s is missing." % name, "drivers", "%s is missing" % name)
        return _row("driver", "fail", "%s doesn't support XMX." % name, "drivers", "%s: no XMX" % name)
    if not pinned and _default_failed(rep):
        return _row("driver", "fail", "%s · Default didn't start." % name, "default_driver",
                    "Default driver didn't start")
    if sup.get("ok") is not True:
        package_missing = not (rep.get("package") or {}).get("present")
        return _row("driver", "neutral", "%s · XMX support unknown." % name,
                    None if package_missing else "diagnostics", "XMX support unknown")
    d = ds["defaults"]
    if not pinned and d.get("restart_needed"):
        new = _option(rep, d.get("selected")) if d.get("selected") in DRIVER_IDS else {"id": "custom", "mesa": None}
        return _row("driver", "pending", "%s now → %s after Game Mode restarts." % (
            driver_name(d.get("active")) if d.get("active") else "Current driver", driver_name(new)), "restart",
            "Restart Game Mode for driver")
    ran = (rep.get("last_run") or {}).get("driver")
    if ds["owner"] == "plugin" and ran and eff and ran.get("id") != eff.get("id"):
        return _row("driver", "pending", "%s saved for next launch." % name, None, "%s next launch" % name,
                    info=True)
    source = "This game" if ds["owner"] == "plugin" else "Set in Steam" if ds["owner"] == "steam" else "Default"
    return _row("driver", "pass", "%s · %s · XMX supported." % (name, source), None, "%s · XMX supported" % name)


# --- XMX -------------------------------------------------------------------------------------------------------------

def missing_component(pkg: Dict) -> Optional[str]:
    """The first part of package.state that is missing or incomplete: the same file sets as the Installed tab."""
    if not pkg.get("present") or any(m.startswith(("layer/", "xmx-stock")) for m in pkg.get("missing") or []):
        return "package"
    parts = pkg.get("parts") or {}
    if not pkg.get("compiler") or parts.get("igc"):
        return "igc"
    if not pkg.get("xess_sdk") or parts.get("sdk"):
        return "sdk"
    if pkg.get("missing"):
        return "package"
    return None


def _driver_cause(rep: Dict) -> bool:
    d = rep["driver_state"]["defaults"]
    o = _option(rep, d.get("selected")) if d.get("selected") in DRIVER_IDS else None
    return bool(o and (not o["available"] or o["xmx"] is False))


def xmx_row(rep: Dict) -> Dict:
    g, s = rep["global"], rep["settings"]
    enabled = g["config"]["enabled"]
    if enabled or s.get("xmx"):
        comp = missing_component(rep.get("package") or {})
        if comp:
            return _row("xmx", "fail", "%s is missing." % COMPONENTS[comp], "repair:" + comp,
                        "%s missing" % COMPONENTS[comp])
    if enabled and (g.get("check") or {}).get("ok") is False:
        if _driver_cause(rep):
            return _row("xmx", "fail", "Game Mode started without XMX.", None, "XMX didn't start")
        return _row("xmx", "fail", "XMX couldn't start in Game Mode.", "diagnostics", "XMX couldn't start")
    per_game = s.get("xmx") and rep.get("route") == "plugin"
    if s.get("xmx") and not g["active"] and not per_game and not rep["driver_state"]["unread"]:
        return _row("xmx", "fail", "XMX is missing from launch options.", "review_options",
                    "XMX missing from launch options")
    lb = rep.get("launch_block") or {}
    needed = lb.get("owner") == "xmx" and lb.get("reason") == "XMX is off."
    if (rep.get("driver") or {}).get("session_source") != "Steam's environment":
        if needed and not enabled:
            return _row("xmx", "fail", "This game needs XMX to start.", "enable_xmx", "Game needs XMX")
        if per_game:
            return _row("xmx", "pass", "Set up for this game only.", None, "XMX for this game")
        return _row("xmx", "neutral", "Couldn't check Game Mode.", "refresh", "Couldn't check Game Mode")
    if enabled and not g["active"]:
        return _row("xmx", "pending", "XMX is off until Game Mode restarts.", "restart", "Restart Game Mode for XMX")
    if not enabled and g["active"]:
        return _row("xmx", "pending", "XMX stays on until Game Mode restarts.", "restart",
                    "Restart Game Mode to turn off XMX")
    if g["active"]:
        return _row("xmx", "pass", "Active in Game Mode.", None, "XMX active")
    if per_game:
        return _row("xmx", "pass", "Set up for this game only.", None, "XMX for this game")
    if needed:
        return _row("xmx", "fail", "This game needs XMX to start.", "enable_xmx", "Game needs XMX")
    return _row("xmx", "neutral", "XMX is off.", "enable_xmx", "XMX is off")


# --- Proton ----------------------------------------------------------------------------------------------------------

def proton_row(rep: Dict) -> Dict:
    name = proton_name(rep.get("proton_name"))
    tool, pf = rep.get("compat_tool"), rep.get("proton_files")
    experimental = name == "Proton Experimental"
    if tool and not pf:
        if tool == "proton_experimental":
            return _row("proton", "fail", "Install Proton Experimental in Steam.", None, "Install Proton Experimental")
        return _row("proton", "fail", "%s isn't installed." % name, "experimental", "%s not installed" % name)
    if rep.get("proton_hides_intel"):
        return _row("proton", "fail", "%s hides the Intel GPU from XeSS." % name,
                    "diagnostics" if experimental else "experimental", "Proton hides the Intel GPU")
    prefix = rep.get("prefix_files") or {}
    if not pf or not prefix.get("ready"):
        if pf and (rep.get("compat") or {}).get("set"):
            return _row("proton", "pending", "Start once with %s." % name, None, "Start once with %s" % name)
        return _row("proton", "neutral", "Start the game once with Proton.", None, "Start the game once")
    g, s = rep["global"], rep["settings"]
    if not (g["active"] or g["config"]["enabled"] or s.get("xmx")):
        return _row("proton", "neutral", "%s · Waiting for XMX setup." % name, None, "Waiting for XMX setup")
    if pf.get("igdext") != "shim":
        return _row("proton", "fail", "%s needs XMX setup again." % name,
                    "diagnostics" if pf.get("hook") == "other" else "repair_proton", "Proton needs XMX setup")
    return _row("proton", "pass", "%s is ready for XMX." % name, None, "%s ready" % name)


# --- Upscaler --------------------------------------------------------------------------------------------------------

def dx11_needed(rep: Dict) -> bool:
    """Injection needs DirectX 11 when its plan has it, or a run of the same executable actually ran DirectX 11."""
    inj = rep.get("injection") or {}
    if (inj.get("plan") or {}).get("dx11"):
        return True
    lr = rep.get("last_run") or {}
    exe = ((lr.get("setup") or {}).get("exe") or "").lower()
    selected = ((inj.get("selected") or {}).get("exe") or "").lower()
    return lr.get("api") == "dx11" and bool(exe) and exe == selected


def upscaler_row(rep: Dict, inputs: Dict, path: str) -> Dict:
    s = rep["settings"]
    inj = rep.get("injection") or {}
    tools = inj.get("tools") or {}
    label = input_label(inputs)
    pend = rep.get("pending_options")
    if pend and pend.get("owner") == "wrapper":
        return _row("upscaler", "fail", "Steam hasn't confirmed the launch options.", "retry_options",
                    "Launch options not confirmed")
    overrides = s.get("inject") or s.get("fsr_xess") or s.get("fg")
    unsafe = rep.get("route") != "plugin" or rep.get("options_problems")
    if overrides and not rep["driver_state"]["unread"] and unsafe:
        return _row("upscaler", "fail", "The game would start without the replacement.", "review_options",
                    "Launch options miss the plugin")
    anticheat = (rep.get("files") or {}).get("anticheat") or []
    replacing = s.get("inject") or s.get("fsr_xess")
    if any(a["name"] == "scan incomplete" for a in anticheat):
        if replacing:
            return _row("upscaler", "fail", "Can't check protection. Turn off replacement.", "disable_replacement",
                        "Can't check protection")
        return _row("upscaler", "neutral", "Couldn't finish checking the game files.", "refresh",
                    "Game scan incomplete")
    if anticheat and replacing:
        return _row("upscaler", "fail", "Anti-cheat blocks the current replacement.", "disable_replacement",
                    "Anti-cheat blocks replacement")
    if anticheat and not rep.get("has_xess"):
        return _row("upscaler", "neutral", "Anti-cheat blocks replacement.", None, "Anti-cheat blocks replacement")
    if s.get("inject") and (s.get("fg") or s.get("fsr_xess")):
        return _row("upscaler", "fail", "Replacement and frame generation conflict.", "disable_fg",
                    "Replacement and FG conflict")
    if s.get("inject"):
        other = [n.lower() for n in inj.get("other") or []]
        if "libxess_dx11.dll" in other:
            return _row("upscaler", "fail", "The game already has a DirectX 11 library.", "diagnostics",
                        "Game has its own DX11 library")
        if other:
            return _row("upscaler", "fail", "Another tool is using this game folder.", "diagnostics",
                        "Another tool in the game folder")
        if not inj.get("selected"):
            if inj.get("candidates"):
                return _row("upscaler", "fail", "The selected game file changed.", "choose_exe", "Game file changed")
            return _row("upscaler", "neutral", "Couldn't find the game executable.", "refresh",
                        "Executable not found")
        if not inj.get("files_ok"):
            if not tools.get("optiscaler"):
                return _row("upscaler", "fail", "OptiScaler files are missing from this game.", "repair:optiscaler",
                            "OptiScaler files missing")
            return _row("upscaler", "fail", "OptiScaler files are missing from this game.", "repair_replacement",
                        "OptiScaler files missing")
        if dx11_needed(rep):
            if not inj.get("bridge"):
                if not inj.get("shared_bridge"):
                    return _row("upscaler", "fail", "DirectX 11 support is missing from the package.", "repair:bridge",
                                "Package lacks DX11 support")
                return _row("upscaler", "fail", "The DirectX 11 bridge is missing from this game.",
                            "repair_replacement", "DX11 bridge missing")
            if (inj.get("dx11_upscaler") or "").lower() != "xess":
                return _row("upscaler", "fail", "DirectX 11 isn't set to XeSS.", "repair_replacement",
                            "DX11 not set to XeSS")
        return _row("upscaler", "pass", "%s · Choose %s in game." % (path, label or "DLSS or FSR"), None, path)
    fg_route = (rep.get("fg") or {})
    if (s.get("fsr_xess") or s.get("fg")) and fg_route.get("route") == "fsr" and fg_route.get("single") \
            and not inj.get("ffx_loader"):
        return _row("upscaler", "fail", "The FidelityFX loader is missing.", "repair:ffx", "FidelityFX loader missing")
    if s.get("fsr_xess"):
        return _row("upscaler", "pass", "Choose FSR and frame generation in game.", None, path)
    if s.get("fg") and fg_route.get("route") == "xess" and not rep.get("has_xess"):
        return _row("upscaler", "pass", "Turn on XeSS frame generation in game.", None, path)
    if rep.get("has_xess"):
        if rep.get("xess_needs_dx12"):
            return _row("upscaler", "pass", "Built-in XeSS · Use DirectX 12.", None, "Built-in XeSS · DX12")
        return _row("upscaler", "pass", "Built-in XeSS · Choose XeSS in game.", None, "Built-in XeSS")
    if s.get("fg"):
        return _row("upscaler", "pass", "Turn on XeSS frame generation in game.", None, path)
    if label:
        return _row("upscaler", "neutral", "%s available. Replacement is off." % label, "enable_replacement",
                    "%s available" % label)
    return _row("upscaler", "neutral", "No XeSS, DLSS or FSR found.", None, "No XeSS, DLSS or FSR", nopath=True)


# --- Last run --------------------------------------------------------------------------------------------------------

RELEVANT = {"driver": ("driver",), "upscaler": ("exe", "inject", "dx11", "bridge", "files", "spoof"),
            "all": ("driver", "xmx", "proton", "exe", "inject", "dx11", "bridge", "files", "spoof", "fsr_xess", "fg")}


def changed(run: Dict, now: Optional[Dict], what: str) -> Optional[bool]:
    """Whether the setup values that matter for what changed since the run; None when the run kept none."""
    then = run.get("setup")
    if not isinstance(then, dict) or not now:
        return None
    return any(then.get(k) != now.get(k) for k in RELEVANT[what] if k in then)


def hang_action(run: Dict, rep: Dict) -> Tuple[Optional[str], Optional[str]]:
    """(action, detail) for a matched GPU hang: Use Mesa main for this game when it would change the driver."""
    drv = run.get("driver")
    if not drv or drv.get("id") not in DRIVER_IDS + ("custom",):
        return "diagnostics", None
    eff = rep["driver_state"]["effective"]
    if eff and eff.get("id") != drv["id"] and (rep.get("support") or {}).get("ok") is True:
        return None, DRIVER_CHANGED
    if drv["id"] == "main":
        return "diagnostics", None
    main = _option(rep, "main")
    if not main["available"] or main["xmx"] is not True:
        return "drivers", None
    if rep["driver_state"]["unread"] or rep["driver_state"]["owner"] == "unknown":
        return "diagnostics", None
    return "use_main", None


def offer_main(run: Dict, rep: Dict) -> bool:
    return bool(run.get("gpu_hang")) and hang_action(run, rep)[0] == "use_main"


def _fallback_lines(run: Dict, up: Dict) -> List[str]:
    f = run.get("fallback") or {}
    label = f.get("label")
    out = ["OptiScaler used %s, not XeSS." % label if label else "OptiScaler used another upscaler, not XeSS."]
    reason = REASONS.get(f.get("reason") or "")
    if reason and not (f.get("reason") == "bridge" and up.get("action") == "repair_replacement" and
                       "DirectX 11" in up.get("text", "")):
        out.append(reason)
    return out


def _api_line(run: Dict) -> Optional[str]:
    if run.get("api") == "dx11" and run.get("planned_api") == "dx12":
        return "Game ran in DX11; setup was DX12 only."
    if run.get("api") == "dx12" and run.get("planned_api") == "dx11":
        return "Game ran in DX12; setup was DX11 only."
    return None


def _gpu_line(run: Dict) -> Optional[str]:
    return {"unavailable": "GPU log unavailable.",
            "ambiguous": "Couldn't link a GPU reset to this game."}.get(run.get("gpu_check"))


def _join(lines) -> Optional[str]:
    lines = [ln for ln in lines if ln]
    return "\n".join(lines) if lines else None


def run_row(rep: Dict, up: Dict, inputs: Dict, setup_ok: bool) -> Dict:
    run = rep.get("last_run") or {}
    choose = "XeSS" if rep.get("has_xess") and not rep["settings"].get("inject") else \
        (input_label(inputs) or "DLSS or FSR")
    if rep.get("running"):
        live = rep.get("live_fallback")
        if live:
            label = live.get("label") or "another upscaler"
            return _row("run", "fail", "OptiScaler is using %s, not XeSS." % label, None,
                        "%s running, not XeSS" % label, live=True)
        if rep.get("running_since"):
            return _row("run", "pending", "Game running. Results after exit.", None, "Game running · Check after exit",
                        live=True)
        return _row("run", "pending", "Game running · Start time unknown.", None, "Game running · Start unknown",
                    live=True)
    status = run.get("status") or "never"
    hang = run.get("gpu_hang")
    gpu_line = _gpu_line(run)
    if hang:
        drv = run.get("driver")
        mesa = mesa_short(drv.get("mesa")) if drv else None
        text = "The driver hung the GPU at {hangTime} (Mesa %s)." % mesa if mesa else "The GPU hung at {hangTime}."
        action, note = hang_action(run, rep)
        lines = []
        if status == "fallback":
            lines += _fallback_lines(run, up)
        lines += [_api_line(run), note]
        if not note and status == "fallback" and changed(run, rep.get("run_setup"), "upscaler"):
            lines.append(SETUP_CHANGED)
        return _row("run", "fail", text, action, "GPU hang {hangTime}" + (" · Mesa %s" % mesa if mesa else ""),
                    _join(lines), hang=True, historical=action is None)
    if status == "fallback":
        lines = _fallback_lines(run, up)
        text, rest = lines[0], lines[1:]
        moved = changed(run, rep.get("run_setup"), "upscaler")
        f = run.get("fallback") or {}
        if moved:
            action = None
        elif up.get("action") in ("repair_replacement", "repair:bridge", "repair:optiscaler"):
            action = None
        elif f.get("reason") in ("bridge", "bridge_failed") and rep["settings"].get("inject"):
            action = "repair_replacement"
        else:
            action = "diagnostics"
        label = f.get("label") or "Another upscaler"
        return _row("run", "fail", text, action, "%s ran instead of XeSS" % label,
                    _join(rest + [_api_line(run), SETUP_CHANGED if moved else None, gpu_line]), historical=bool(moved))
    moved_all = changed(run, rep.get("run_setup"), "all")
    after = SETUP_CHANGED if moved_all else None
    if status == "refused":
        why = (run.get("result") or "").partition(":")[2].strip()
        return _row("run", "fail", "The game didn't start.", None if moved_all else "diagnostics",
                    "Game didn't start", _join([why[:80] if why else None, after, gpu_line]),
                    historical=bool(moved_all))
    if status == "unchanged":
        return _row("run", "fail", "The game started without the plugin.", None if moved_all else "review_options",
                    "Started without the plugin", _join([after, gpu_line]), historical=bool(moved_all))
    if status == "compile_failed":
        broken = not (rep.get("package") or {}).get("compiler")
        return _row("run", "fail", "XeSS couldn't use XMX.", None if moved_all else
                    ("repair:igc" if broken else "diagnostics"), "XeSS couldn't use XMX",
                    _join([after, gpu_line]), historical=bool(moved_all))
    if status == "dlss_hidden":
        return _row("run", "neutral", "DLSS may be hidden in this game.",
                    "diagnostics" if rep["settings"].get("spoof") else "review_spoof", "DLSS may be hidden",
                    _join([after, gpu_line]))
    if status == "not_used":
        return _row("run", "neutral", "XeSS wasn't used. Choose %s in game." % choose, None, "XeSS wasn't used",
                    _join([after, gpu_line]))
    if status == "no_canary":
        if run.get("used"):
            return _row("run", "neutral", "XeSS started. XMX wasn't confirmed.", "diagnostics",
                        "XeSS started · XMX unconfirmed", _join([after, gpu_line]))
        return _row("run", "neutral", "Couldn't confirm XMX for this run.", "diagnostics", "XMX not confirmed",
                    _join([after, gpu_line]))
    if status == "xmx":
        if run.get("used") is True:
            if moved_all:
                return _row("run", "neutral", "Previous setup · XeSS ran on XMX.", None,
                            "Previous setup · XeSS on XMX", gpu_line)
            return _row("run", "pass", "XeSS ran on XMX.", None, "XeSS ran on XMX · {endTime}"
                        if run.get("end") else "XeSS ran on XMX", gpu_line)
        return _row("run", "neutral", "XMX was available. XeSS use wasn't confirmed.", None,
                    "XMX available · Use unknown", _join([after, gpu_line]))
    if status == "xmx_other":
        return _row("run", "neutral", "No matching run to check.", None, "No matching run")
    return _row("run", "neutral", "Not run yet.", None,
                "Start the game and choose %s" % choose if setup_ok else "Not run yet")


# --- the whole list, the leading row, its short form -----------------------------------------------------------------

def _launch_owner(rep: Dict) -> Optional[str]:
    return (rep.get("launch_block") or {}).get("owner")


def primary(rows: List[Dict], rep: Dict) -> str:
    """One leading row, the list keeps its order: a live failure, an unresolved GPU hang, what would refuse the
    launch, an unconfirmed Steam edit, the first failed setup check with a fix, a run failure not yet addressed, a
    restart, a missing prerequisite or no path, else the run."""
    by = {r["id"]: r for r in rows}
    setup = [by[i] for i in SETUP_IDS]
    run = by["run"]
    if run.get("live") and run["state"] == "fail":
        return "run"
    if run.get("hang") and run["action"] and not run.get("historical"):
        return "run"
    owner = _launch_owner(rep)
    if owner in by and by[owner]["state"] in ("fail", "pending"):
        return owner
    for r in setup:
        if r["action"] == "retry_options":
            return r["id"]
    for r in setup:
        if r["state"] == "fail" and r["action"]:
            return r["id"]
    if run["state"] == "fail" and not run.get("historical") and not run.get("live"):
        return "run"
    for r in setup:
        if r["action"] == "restart":
            return r["id"]
    for r in setup:
        if r["state"] == "fail":
            return r["id"]
    if by["upscaler"].get("nopath"):
        return "upscaler"
    for r in setup:
        if r["state"] in ("neutral", "pending") and r["action"]:
            return r["id"]
    for r in setup:
        if r["state"] in ("neutral", "pending") and not r.get("info"):
            return r["id"]
    return "run"


def build(rep: Dict, inputs: Dict, path: str) -> Tuple[List[Dict], Dict]:
    """(checklist, tile): five ChecklistRows and the Tile of the leading one."""
    up = upscaler_row(rep, inputs, path)
    setup = [driver_row(rep), xmx_row(rep), proton_row(rep), up]
    setup_ok = all(r["state"] == "pass" for r in setup)
    run = run_row(rep, up, inputs, setup_ok)
    rows = setup + [run]
    if (rep.get("last_run") or {}).get("status") == "refused" and _launch_owner(rep) in SETUP_IDS:
        r = next(r for r in rows if r["id"] == _launch_owner(rep))
        r["detail"] = _join([r["detail"], "Launch blocked."])
    lead = primary(rows, rep)
    row = next(r for r in rows if r["id"] == lead)
    compact = row["compact"]
    if lead == "run" and row["state"] == "fail" and row.get("historical"):
        compact = "Changes saved. Run again to check."
    tile = {"appid": rep["appid"], "primary": lead, "state": row["state"], "compact": compact}
    run = rep.get("last_run") or {}
    times = {"hangTime": (run.get("gpu_hang") or {}).get("time"), "endTime": run.get("end")}
    times = {k: v for k, v in times.items() if v and "{%s}" % k in compact}
    if times:
        # a card has no run record: the times its compact line names
        tile["times"] = times
    return [public(r) for r in rows], tile


def public(row: Dict) -> Dict:
    return {k: row[k] for k in ("id", "state", "text", "detail", "action")}


# --- the notice after a run ------------------------------------------------------------------------------------------

def notice(run: Dict, *, expects: bool, first: bool, offer: bool) -> Optional[Dict]:
    """One toast per run: a matched GPU hang first, then OptiScaler's fallback, other failures by their row, and
    success only the first time after a change. Times stay "{hangTime}" for the frontend."""
    hang = run.get("gpu_hang")
    if hang:
        drv = run.get("driver")
        mesa = mesa_short(drv.get("mesa")) if drv else None
        return {"title": "GPU hang at {hangTime}" + (" · Mesa %s" % mesa if mesa else ""),
                "body": "Try Mesa main for this game." if offer else "Open XeSS to check the driver.",
                "critical": True}
    if not expects:
        return None
    status = run.get("status")
    if status == "fallback":
        f = run.get("fallback") or {}
        label = f.get("label")
        return {"title": "%s ran, not XeSS" % label if label else "XeSS wasn't used",
                "body": "DX11 bridge missing. Repair replacement." if f.get("reason") == "bridge"
                else "Open XeSS to check this run.", "critical": True}
    if status == "xmx":
        if not first:
            return None
        if run.get("used") is True:
            return {"title": "XeSS ran on XMX ✓", "body": "XeSS upscaled on the XMX units.", "critical": False}
        return {"title": "XMX available", "body": "XeSS use wasn't confirmed.", "critical": False}
    simple = {
        "refused": ("The game didn't start", "Open XeSS for the reason."),
        "unchanged": ("Started without the plugin", "Review launch options in XeSS."),
        "compile_failed": ("XeSS couldn't use XMX", "Open XeSS to check this run."),
        "dlss_hidden": ("DLSS may be hidden", "Try GPU spoofing in XeSS."),
        "not_used": ("XeSS wasn't used", "Choose DLSS or FSR in game."),
        "no_canary": ("XMX not confirmed", "Open XeSS to check this run."),
    }
    if status not in simple:
        return None
    title, body = simple[status]
    return {"title": title, "body": body, "critical": status in ("refused", "unchanged", "compile_failed")}
