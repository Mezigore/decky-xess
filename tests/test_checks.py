"""The five checks, the leading one and its short form, the notice after a run, from made-up report facts."""

import copy

import pytest

from decky_xess import checks, verify

SYSTEM = {"id": "system", "mesa": "26.3.2"}
MAIN = {"id": "main", "mesa": "27.0.0-devel"}
CHOICES = [{"id": "system", "mesa": "26.3.2", "available": True, "xmx": True},
           {"id": "stable", "mesa": None, "available": False, "xmx": None},
           {"id": "main", "mesa": "27.0.0-devel", "available": True, "xmx": True}]
INPUTS = {"xess": None, "dlss": True, "fsr": "2.2", "fg": None}
PATH = "DLSS/FSR → XeSS 2.0.2"
SETUP = {"driver": SYSTEM, "xmx": True, "proton": "Proton Experimental", "exe": "AloneInTheDark-Win64-Shipping.exe",
         "inject": True, "dx11": False, "bridge": False, "files": True, "spoof": False, "fsr_xess": False, "fg": 0}


def facts(**over):
    """An injected DLSS/FSR game with every setup check passing and no run yet; over: replaced keys, and
    "a.b" for one key inside."""
    rep = {
        "appid": 1310410, "running": False, "running_since": None, "live_fallback": None, "recorded_options": False,
        "settings": {"xmx": False, "inject": True, "inject_exe": SETUP["exe"], "fsr_xess": False, "fg": 0,
                     "spoof": False, "overlay": False},
        "global": {"config": {"enabled": True}, "active": True, "check": {"ok": True}, "restart_needed": False},
        "driver_state": {"unread": False, "owner": "steam", "selected": "system", "effective": SYSTEM,
                         "blocked": None, "choices": copy.deepcopy(CHOICES),
                         "defaults": {"selected": "main", "saved": True, "active": MAIN, "restart_needed": False}},
        "pending_options": None, "support": {"ok": True, "reason": "layer: supported"},
        "gpu": {"card": "card1", "device": "0xb082"},
        "package": {"present": True, "missing": [], "compiler": True, "xess_sdk": "v3.0.2"},
        "driver": {"session_source": "Steam's environment"}, "route": "plugin", "options_problems": [],
        "launch_block": None, "proton_name": "Proton - Experimental", "compat_tool": None,
        "proton_files": {"name": "Proton - Experimental", "igdext": "shim", "hook": "ours"},
        "proton_hides_intel": False, "prefix_files": {"ready": True}, "compat": None,
        "injection": {"tools": {"optiscaler": "/opti", "libxess": "2.0.2.68"}, "other": [],
                      "selected": {"dir": "AloneInTheDark/Binaries/Win64", "exe": SETUP["exe"]}, "candidates": [{}],
                      "files_ok": True, "bridge": False, "shared_bridge": True, "dx11_upscaler": "auto",
                      "plan": {"dx11": False}, "ffx_loader": False},
        "files": {"anticheat": []}, "has_xess": False, "has_dlss_fsr": True, "fg": {"route": None},
        "xess_needs_dx12": False, "last_run": verify.normalize({"status": "never"}), "run_setup": dict(SETUP),
    }
    for k, v in over.items():
        if "." in k:
            a, b = k.split(".", 1)
            rep[a] = dict(rep[a], **{b: v})
        else:
            rep[k] = v
    return rep


def rows(rep, inputs=INPUTS, path=PATH):
    lst, tile = checks.build(rep, inputs, path)
    assert [r["id"] for r in lst] == list(checks.CHECK_IDS)
    lead = next(r for r in lst if r["id"] == tile["primary"])
    assert tile["state"] == lead["state"]
    return {r["id"]: r for r in lst}, tile


def row(rep, id_, inputs=INPUTS, path=PATH):
    r = rows(rep, inputs, path)[0][id_]
    return r["state"], r["text"], r["action"]


def hang_run(**over):
    """Alone in the Dark, 2026-12-28 17:19-17:23: FSR 2.2 in DirectX 11 (DX12-only setup) and a GPU hang."""
    run = {"status": "fallback", "start": 1798480740.0, "end": 1798480990.0, "time": 1798480995.0,
           "driver": SYSTEM, "planned_api": "dx12", "api": "dx11", "gpu_check": "matched",
           "gpu_hang": {"time": 1798480933.5, "lines": []},
           "fallback": {"name": "fsr22", "label": "FSR 2.2", "reason": "bridge"}, "used": False,
           "setup": dict(SETUP)}
    run.update(over)
    return verify.normalize(run)


# --- Driver ------------------------------------------------------------------------------------------------------

def test_driver_rows():
    assert row(facts(), "driver") == ("pass", "System 26.3.2 · Set in Steam · XMX supported.", None)
    assert row(facts(**{"driver_state.owner": "plugin"}), "driver")[1] == "System 26.3.2 · This game · XMX supported."
    inherited = facts(**{"driver_state.owner": "inherited", "driver_state.effective": MAIN})
    assert row(inherited, "driver") == ("pass", "Mesa main 27.0-devel · Default · XMX supported.", None)
    pending = {"kind": "on", "expected": "x", "owner": "driver"}
    assert row(facts(pending_options=pending), "driver") == (
        "pending", "Steam hasn't confirmed the driver change.", "retry_options")
    assert row(facts(**{"driver_state.unread": True}), "driver") == (
        "neutral", "Steam didn't return the launch options.", "refresh")
    assert row(facts(**{"driver_state.owner": "unknown", "driver_state.effective": None}), "driver") == (
        "fail", "The driver in launch options is unclear.", "review_options")
    stable = facts(**{"driver_state.selected": "stable", "driver_state.effective": {"id": "stable", "mesa": None}})
    assert row(stable, "driver") == ("fail", "Stable is missing.", "drivers")
    assert row(facts(gpu=None), "driver") == ("fail", "No supported Intel GPU found.", "diagnostics")
    listless = facts(support={"ok": False, "reason": "GPU 0x1234 is not in the layer's list (Xe2 and Xe3 only)"})
    assert row(listless, "driver")[1] == "No supported Intel GPU found."
    old = facts(support={"ok": False, "reason": "XMX not available with Mesa 25.0.1"},
                **{"driver_state.effective": {"id": "custom", "mesa": "25.0.1"}})
    assert row(old, "driver") == ("fail", "Custom 25.0.1 doesn't support XMX.", "drivers")
    gone = facts(support={"ok": False, "reason": "driver library missing: /x.so"})
    assert row(gone, "driver") == ("fail", "System 26.3.2 is missing.", "drivers")
    unknown = facts(support={"ok": None, "reason": "Mesa version not found"})
    assert row(unknown, "driver") == ("neutral", "System 26.3.2 · XMX support unknown.", "diagnostics")
    no_package = facts(support={"ok": None, "reason": "not installed"}, **{"package.present": False})
    assert row(no_package, "driver")[2] is None   # the XMX check owns the package
    restart = facts(**{"driver_state.owner": "inherited", "driver_state.effective": SYSTEM,
                       "driver_state.defaults": {"selected": "main", "saved": True, "active": SYSTEM,
                                                 "restart_needed": True}})
    assert row(restart, "driver") == ("pending", "System 26.3.2 now → Mesa main 27.0-devel after Game Mode restarts.",
                                      "restart")
    fell_back = facts(**{"global.check": {"ok": False}, "driver_state.owner": "inherited",
                         "driver_state.defaults": {"selected": "main", "saved": True, "active": SYSTEM,
                                                   "restart_needed": False}})
    assert row(fell_back, "driver") == ("fail", "System 26.3.2 · Default didn't start.", "default_driver")
    # Steam confirmed this game's new driver after its last run
    saved = facts(**{"driver_state.owner": "plugin", "driver_state.selected": "main", "driver_state.effective": MAIN,
                     "last_run": hang_run()})
    assert row(saved, "driver") == ("pending", "Mesa main 27.0-devel saved for next launch.", None)
    # a library card from recorded options doesn't name a hand-made driver
    assert row(facts(recorded_options=True), "driver") == ("neutral", "Driver set in Steam.", None)


# --- XMX ---------------------------------------------------------------------------------------------------------

def test_xmx_rows():
    assert row(facts(), "xmx") == ("pass", "Active in Game Mode.", None)
    assert row(facts(**{"package.present": False}), "xmx") == ("fail", "xess-xmx-linux is missing.", "repair:package")
    assert row(facts(**{"package.compiler": False}), "xmx") == ("fail", "Intel compiler is missing.", "repair:igc")
    assert row(facts(**{"package.xess_sdk": None}), "xmx") == ("fail", "XeSS SDK is missing.", "repair:sdk")
    failed = facts(**{"global.check": {"ok": False}, "global.active": False})
    assert row(failed, "xmx") == ("fail", "XMX couldn't start in Game Mode.", "diagnostics")
    no_main = copy.deepcopy(CHOICES)
    no_main[2].update(available=False)
    by_driver = facts(**{"global.check": {"ok": False}, "global.active": False, "driver_state.choices": no_main})
    assert row(by_driver, "xmx") == ("fail", "Game Mode started without XMX.", None)
    assert row(facts(**{"global.active": False}), "xmx") == (
        "pending", "XMX is off until Game Mode restarts.", "restart")
    assert row(facts(**{"global.config": {"enabled": False}}), "xmx") == (
        "pending", "XMX stays on until Game Mode restarts.", "restart")
    off = {"global.config": {"enabled": False}, "global.active": False}
    assert row(facts(**off), "xmx") == ("neutral", "XMX is off.", "enable_xmx")
    per_game = dict(off, **{"settings.xmx": True})
    assert row(facts(**per_game), "xmx") == ("pass", "Set up for this game only.", None)
    assert row(facts(route="none", **per_game), "xmx") == (
        "fail", "XMX is missing from launch options.", "review_options")
    needs = facts(launch_block={"reason": "XMX is off.", "tip": "", "owner": "xmx"}, **off)
    assert row(needs, "xmx") == ("fail", "This game needs XMX to start.", "enable_xmx")
    assert row(facts(**{"driver.session_source": "environment.d"}), "xmx") == (
        "neutral", "Couldn't check Game Mode.", "refresh")


# --- Proton ------------------------------------------------------------------------------------------------------

def test_proton_rows():
    assert row(facts(), "proton") == ("pass", "Proton Experimental is ready for XMX.", None)
    assert row(facts(compat_tool="proton_9", proton_name="Proton 9.0", proton_files=None), "proton") == (
        "fail", "Proton 9.0 isn't installed.", "experimental")
    assert row(facts(compat_tool="proton_experimental", proton_files=None), "proton") == (
        "fail", "Install Proton Experimental in Steam.", None)
    hides = facts(proton_name="Proton 9.0", proton_hides_intel=True)
    assert row(hides, "proton") == ("fail", "Proton 9.0 hides the Intel GPU from XeSS.", "experimental")
    assert row(facts(proton_hides_intel=True), "proton")[2] == "diagnostics"   # already Experimental
    assert row(facts(prefix_files=None), "proton") == ("neutral", "Start the game once with Proton.", None)
    switched = facts(prefix_files={"ready": False}, compat={"set": "proton_experimental"})
    assert row(switched, "proton") == ("pending", "Start once with Proton Experimental.", None)
    waiting = facts(**{"global.config": {"enabled": False}, "global.active": False})
    assert row(waiting, "proton") == ("neutral", "Proton Experimental · Waiting for XMX setup.", None)
    stock = facts(**{"proton_files.igdext": "stock"})
    assert row(stock, "proton") == ("fail", "Proton Experimental needs XMX setup again.", "repair_proton")
    foreign = facts(**{"proton_files.igdext": "stock", "proton_files.hook": "other"})
    assert row(foreign, "proton")[2] == "diagnostics"


# --- Upscaler ----------------------------------------------------------------------------------------------------

def test_upscaler_rows():
    assert row(facts(), "upscaler") == ("pass", "DLSS/FSR → XeSS 2.0.2 · Choose DLSS or FSR in game.", None)
    pend = {"kind": "on", "expected": "x", "owner": "wrapper"}
    assert row(facts(pending_options=pend), "upscaler") == (
        "fail", "Steam hasn't confirmed the launch options.", "retry_options")
    assert row(facts(route="none"), "upscaler") == (
        "fail", "The game would start without the replacement.", "review_options")
    assert row(facts(options_problems=["unbalanced quote"]), "upscaler")[1] == \
        "The game would start without the replacement."
    scan = {"anticheat": [{"name": "scan incomplete", "path": ""}]}
    assert row(facts(files=scan), "upscaler") == (
        "fail", "Can't check protection. Turn off replacement.", "disable_replacement")
    assert row(facts(files=scan, **{"settings.inject": False}), "upscaler") == (
        "neutral", "Couldn't finish checking the game files.", "refresh")
    eac = {"anticheat": [{"name": "EasyAntiCheat", "path": ""}]}
    assert row(facts(files=eac), "upscaler") == (
        "fail", "Anti-cheat blocks the current replacement.", "disable_replacement")
    assert row(facts(files=eac, **{"settings.inject": False}), "upscaler") == (
        "neutral", "Anti-cheat blocks replacement.", None)
    assert row(facts(files=eac, has_xess=True, **{"settings.inject": False}), "upscaler")[1] == \
        "Built-in XeSS · Choose XeSS in game."
    assert row(facts(**{"settings.fg": 2}), "upscaler") == (
        "fail", "Replacement and frame generation conflict.", "disable_fg")
    assert row(facts(**{"injection.other": ["libxess_dx11.dll"]}), "upscaler") == (
        "fail", "The game already has a DirectX 11 library.", "diagnostics")
    assert row(facts(**{"injection.other": ["winmm.dll"]}), "upscaler") == (
        "fail", "Another tool is using this game folder.", "diagnostics")
    assert row(facts(**{"injection.selected": None}), "upscaler") == (
        "fail", "The selected game file changed.", "choose_exe")
    assert row(facts(**{"injection.selected": None, "injection.candidates": []}), "upscaler") == (
        "neutral", "Couldn't find the game executable.", "refresh")
    dx11 = {"injection.plan": {"dx11": True}}
    assert row(facts(**dict(dx11, **{"injection.shared_bridge": False})), "upscaler") == (
        "fail", "DirectX 11 support is missing from the package.", "repair:bridge")
    assert row(facts(**dx11), "upscaler") == (
        "fail", "The DirectX 11 bridge is missing from this game.", "repair_replacement")
    assert row(facts(**dict(dx11, **{"injection.bridge": True})), "upscaler") == (
        "fail", "DirectX 11 isn't set to XeSS.", "repair_replacement")
    ready = dict(dx11, **{"injection.bridge": True, "injection.dx11_upscaler": "xess"})
    assert row(facts(**ready), "upscaler")[0] == "pass"
    assert row(facts(**{"injection.files_ok": False}), "upscaler") == (
        "fail", "OptiScaler files are missing from this game.", "repair_replacement")
    assert row(facts(**{"injection.files_ok": False, "injection.tools": {}}), "upscaler")[2] == "repair:optiscaler"
    fsr = {"settings.inject": False, "settings.fsr_xess": True, "fg": {"route": "fsr", "single": True}}
    assert row(facts(**fsr), "upscaler") == ("fail", "The FidelityFX loader is missing.", "repair:ffx")
    assert row(facts(**dict(fsr, **{"injection.ffx_loader": True})), "upscaler") == (
        "pass", "Choose FSR and frame generation in game.", None)
    native_fg = {"settings.inject": False, "settings.fg": 2, "fg": {"route": "xess"}}
    assert row(facts(**native_fg), "upscaler") == ("pass", "Turn on XeSS frame generation in game.", None)
    native = {"settings.inject": False, "has_xess": True}
    assert row(facts(**native), "upscaler") == ("pass", "Built-in XeSS · Choose XeSS in game.", None)
    assert row(facts(xess_needs_dx12=True, **native), "upscaler")[1] == "Built-in XeSS · Use DirectX 12."
    off = {"settings.inject": False}
    assert row(facts(**off), "upscaler") == ("neutral", "DLSS or FSR available. Replacement is off.",
                                             "enable_replacement")
    assert row(facts(**off), "upscaler", dict(INPUTS, fsr=False))[1] == "DLSS available. Replacement is off."
    none = dict(INPUTS, dlss=False, fsr=False)
    assert row(facts(**off), "upscaler", none) == ("neutral", "No XeSS, DLSS or FSR found.", None)


def test_a_dx11_run_keeps_dx11_required():
    """A newer guessed DX12-only plan doesn't erase a run of the same executable in DirectX 11."""
    rep = facts(last_run=hang_run())
    assert row(rep, "upscaler") == ("fail", "The DirectX 11 bridge is missing from this game.", "repair_replacement")
    other_exe = facts(last_run=hang_run(setup=dict(SETUP, exe="Other.exe")))
    assert row(other_exe, "upscaler")[0] == "pass"


# --- Last run ----------------------------------------------------------------------------------------------------

def test_run_rows():
    def run(status, **kw):
        return facts(last_run=verify.normalize(dict({"status": status, "start": 1.0, "end": 2.0,
                                                     "setup": dict(SETUP)}, **kw)))
    assert row(facts(), "run") == ("neutral", "Not run yet.", None)
    assert row(run("xmx", used=True), "run") == ("pass", "XeSS ran on XMX.", None)
    assert row(run("xmx", used=False), "run") == ("neutral", "XMX was available. XeSS use wasn't confirmed.", None)
    assert row(run("xmx", used=None), "run")[1] == "XMX was available. XeSS use wasn't confirmed."
    assert row(run("no_canary"), "run") == ("neutral", "Couldn't confirm XMX for this run.", "diagnostics")
    assert row(run("no_canary", used=True), "run")[1] == "XeSS started. XMX wasn't confirmed."
    assert row(run("not_used"), "run") == ("neutral", "XeSS wasn't used. Choose DLSS or FSR in game.", None)
    assert row(run("dlss_hidden"), "run") == ("neutral", "DLSS may be hidden in this game.", "review_spoof")
    assert row(facts(last_run=run("dlss_hidden")["last_run"], **{"settings.spoof": True}), "run")[2] == "diagnostics"
    assert row(run("compile_failed"), "run") == ("fail", "XeSS couldn't use XMX.", "diagnostics")
    broken = facts(last_run=run("compile_failed")["last_run"], **{"package.compiler": False})
    assert row(broken, "run")[2] == "repair:igc"
    refused = run("refused", result="refused: no compiler")
    assert row(refused, "run") == ("fail", "The game didn't start.", "diagnostics")
    assert rows(refused)[0]["run"]["detail"] == "no compiler"
    assert row(run("unchanged"), "run") == ("fail", "The game started without the plugin.", "review_options")
    assert row(run("xmx_other"), "run") == ("neutral", "No matching run to check.", None)
    unknown = run("fallback", fallback={"name": "x", "label": None, "reason": None})
    assert row(unknown, "run")[1] == "OptiScaler used another upscaler, not XeSS."
    # a prior success with the setup changed since never verifies the new one
    changed = facts(last_run=run("xmx", used=True)["last_run"], run_setup=dict(SETUP, driver=MAIN))
    assert row(changed, "run") == ("neutral", "Previous setup · XeSS ran on XMX.", None)
    # the GPU log: neither an all-clear nor a hang
    assert rows(run("xmx", used=True, gpu_check="unavailable"))[0]["run"]["detail"] == "GPU log unavailable."
    assert rows(run("xmx", used=True, gpu_check="ambiguous"))[0]["run"]["detail"] == \
        "Couldn't link a GPU reset to this game."


def test_running_rows():
    running = facts(running=True, running_since=100.0, last_run=hang_run())
    # never the previous run's results as live
    assert row(running, "run") == ("pending", "Game running. Results after exit.", None)
    assert rows(facts(running=True, running_since=100.0))[1]["compact"] == "Game running · Check after exit"
    assert row(facts(running=True), "run") == ("pending", "Game running · Start time unknown.", None)
    live = facts(running=True, running_since=100.0, live_fallback={"name": "fsr22", "label": "FSR 2.2"})
    assert row(live, "run") == ("fail", "OptiScaler is using FSR 2.2, not XeSS.", None)
    assert rows(live)[1]["primary"] == "run"


def test_hang_and_fallback_are_two_facts():
    lst, tile = rows(facts(last_run=hang_run()))
    assert lst["run"] == {"id": "run", "state": "fail", "action": "use_main",
                          "text": "The driver hung the GPU at {hangTime} (Mesa 26.3.2).",
                          "detail": "OptiScaler used FSR 2.2, not XeSS.\nGame ran in DX11; setup was DX12 only."}
    # a card has no run record: its tokens' times come with it
    assert tile == {"appid": 1310410, "primary": "run", "state": "fail", "compact": "GPU hang {hangTime} · Mesa 26.3.2",
                    "times": {"hangTime": 1798480933.5}}
    # the Upscaler check has the bridge's repair: never the same fix twice
    assert lst["upscaler"]["action"] == "repair_replacement"
    unknown = rows(facts(last_run=hang_run(driver=None)))[0]["run"]
    assert (unknown["text"], unknown["action"]) == ("The GPU hung at {hangTime}.", "diagnostics")


def test_priority_hang_then_bridge_then_run_again():
    """Hang + FSR 2.2 + missing bridge: Use Mesa main, then Repair replacement, then run again."""
    rep = facts(last_run=hang_run())
    assert rows(rep)[1]["primary"] == "run"                    # the unresolved hang leads
    # Use Mesa main: the game's driver is main now; the hang is history, dated, without a button
    rep = facts(last_run=hang_run(), run_setup=dict(SETUP, driver=MAIN),
                **{"driver_state.owner": "plugin", "driver_state.selected": "main", "driver_state.effective": MAIN})
    lst, tile = rows(rep)
    assert lst["run"]["action"] is None and lst["run"]["text"].startswith("The driver hung the GPU at {hangTime}")
    assert lst["run"]["detail"].endswith("Driver changed. Run again to check.")
    assert (tile["primary"], tile["compact"]) == ("upscaler", "DX11 bridge missing")
    # Repair replacement: bridge and Dx11Upscaler=xess in the game folder
    fixed = dict(SETUP, driver=MAIN, dx11=True, bridge=True)
    rep = facts(last_run=hang_run(), run_setup=fixed,
                **{"driver_state.owner": "plugin", "driver_state.selected": "main", "driver_state.effective": MAIN,
                   "injection.bridge": True, "injection.dx11_upscaler": "xess", "injection.plan": {"dx11": True}})
    lst, tile = rows(rep)
    assert lst["upscaler"]["state"] == "pass" and lst["run"]["state"] == "fail"
    assert (tile["primary"], tile["state"], tile["compact"]) == ("run", "fail", "Changes saved. Run again to check.")


def test_priority_order():
    # a live failure leads
    live = facts(running=True, running_since=1.0, live_fallback={"label": "FSR 2.2"},
                 pending_options={"kind": "on", "expected": "", "owner": "wrapper"})
    assert rows(live)[1]["primary"] == "run"
    # an unresolved hang over a launch refusal
    blocked = {"launch_block": {"reason": "Proton hides the Intel GPU.", "tip": "", "owner": "proton"},
               "proton_hides_intel": True, "proton_name": "Proton 9.0"}
    assert rows(facts(last_run=hang_run(), **blocked))[1]["primary"] == "run"
    # the launch refusal's owner over an earlier failed check
    assert rows(facts(gpu=None, **blocked))[1]["primary"] == "proton"
    # an unconfirmed Steam edit over a failed check
    pend = facts(gpu=None, pending_options={"kind": "on", "expected": "", "owner": "wrapper"})
    assert rows(pend)[1]["primary"] == "upscaler"
    # the first failed check with a fix, in order
    assert rows(facts(gpu=None, proton_hides_intel=True))[1]["primary"] == "driver"
    # a run failure over a restart
    restart = {"global.active": False}
    fallback = hang_run(gpu_check="clear", gpu_hang=None, setup=dict(SETUP, dx11=False))
    lst, tile = rows(facts(last_run=fallback, **dict(restart, **{"injection.plan": {"dx11": False}})))
    assert tile["primary"] == "upscaler"   # the run's DX11 makes the bridge a setup failure first
    lst, tile = rows(facts(last_run=hang_run(gpu_check="clear", gpu_hang=None, api=None), **restart))
    assert tile["primary"] == "run" and tile["compact"] == "FSR 2.2 ran instead of XeSS"
    # a restart over an optional suggestion
    assert rows(facts(**dict(restart, **{"settings.inject": False})))[1]["primary"] == "xmx"
    # no path outranks turning things on
    off = {"global.config": {"enabled": False}, "global.active": False, "settings.inject": False}
    nothing = dict(INPUTS, dlss=False, fsr=False)
    assert rows(facts(**off), nothing)[1]["primary"] == "upscaler"
    assert rows(facts(**off))[1]["primary"] == "xmx"
    # all good: the run
    lst, tile = rows(facts(last_run=verify.normalize({"status": "xmx", "used": True, "end": 5.0,
                                                      "setup": dict(SETUP)})))
    assert (tile["primary"], tile["state"], tile["compact"]) == ("run", "pass", "XeSS ran on XMX · {endTime}")
    assert tile["times"] == {"endTime": 5.0}
    lst, tile = rows(facts())
    assert tile["compact"] == "Start the game and choose DLSS or FSR"


def test_refused_launch_marks_the_owner():
    rep = facts(last_run=verify.normalize({"status": "refused", "result": "refused: XMX is off", "start": 1.0}),
                launch_block={"reason": "XMX is off.", "tip": "", "owner": "xmx"},
                **{"global.config": {"enabled": False}, "global.active": False})
    lst, tile = rows(rep)
    assert lst["xmx"]["detail"] == "Launch blocked." and tile["primary"] == "xmx"


# --- Use Mesa main ----------------------------------------------------------------------------------------------

def test_offer_main_rules():
    run = hang_run()
    assert checks.offer_main(run, facts()) is True
    assert checks.hang_action(run, facts()) == ("use_main", None)
    # main was the driver that hung
    on_main = hang_run(driver=MAIN)
    assert checks.hang_action(on_main, facts(**{"driver_state.effective": MAIN})) == ("diagnostics", None)
    assert checks.offer_main(on_main, facts(**{"driver_state.effective": MAIN})) is False
    # main missing or without XMX: choose another driver
    no_main = copy.deepcopy(CHOICES)
    no_main[2].update(available=False)
    assert checks.hang_action(run, facts(**{"driver_state.choices": no_main})) == ("drivers", None)
    no_xmx = copy.deepcopy(CHOICES)
    no_xmx[2].update(xmx=False)
    assert checks.offer_main(run, facts(**{"driver_state.choices": no_xmx})) is False
    # another supported driver chosen since: no button, the old facts stay
    stable = {"id": "stable", "mesa": "26.3.3"}
    assert checks.hang_action(run, facts(**{"driver_state.effective": stable})) == (None, checks.DRIVER_CHANGED)
    # the driver at the run is unknown
    assert checks.hang_action(hang_run(driver=None), facts()) == ("diagnostics", None)
    # no hang, no offer
    assert checks.offer_main(hang_run(gpu_check="clear", gpu_hang=None), facts()) is False


# --- the notice --------------------------------------------------------------------------------------------------

def test_notices():
    n = checks.notice(hang_run(), expects=False, first=False, offer=True)
    # the matched hang wins even when no XMX was expected
    assert n == {"title": "GPU hang at {hangTime} · Mesa 26.3.2", "body": "Try Mesa main for this game.",
                 "critical": True}
    assert checks.notice(hang_run(), expects=True, first=True, offer=False)["body"] == "Open XeSS to check the driver."
    assert checks.notice(hang_run(driver=None), expects=True, first=True, offer=False)["title"] == \
        "GPU hang at {hangTime}"
    fsr = hang_run(gpu_check="clear", gpu_hang=None)
    assert checks.notice(fsr, expects=True, first=False, offer=False) == {
        "title": "FSR 2.2 ran, not XeSS", "body": "DX11 bridge missing. Repair replacement.", "critical": True}
    init = hang_run(gpu_check="clear", gpu_hang=None, fallback={"name": "fsr21", "label": "FSR 2.1", "reason": "init"})
    assert checks.notice(init, expects=True, first=False, offer=False)["body"] == "Open XeSS to check this run."
    assert checks.notice(fsr, expects=False, first=True, offer=False) is None
    ok = verify.normalize({"status": "xmx", "used": True})
    assert checks.notice(ok, expects=True, first=True, offer=False)["title"] == "XeSS ran on XMX ✓"
    assert checks.notice(ok, expects=True, first=False, offer=False) is None
    avail = verify.normalize({"status": "xmx", "used": False})
    assert checks.notice(avail, expects=True, first=True, offer=False)["title"] == "XMX available"
    for status in ("refused", "unchanged", "compile_failed", "dlss_hidden", "not_used", "no_canary"):
        n = checks.notice(verify.normalize({"status": status}), expects=True, first=False, offer=False)
        assert len(n["title"]) <= 45 and len(n["body"]) <= 45, status
    assert checks.notice(verify.normalize({"status": "never"}), expects=True, first=True, offer=False) is None


# --- names -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("d,name", [(SYSTEM, "System 26.3.2"), ({"id": "stable", "mesa": "26.3.3"}, "Stable 26.3.3"),
                                    (MAIN, "Mesa main 27.0-devel"), ({"id": "custom", "mesa": None}, "Custom"),
                                    (None, "The driver")])
def test_driver_names(d, name):
    assert checks.driver_name(d) == name


def test_compact_lengths():
    """Short forms stay about 34 characters, whatever the check."""
    variants = [facts(gpu=None), facts(**{"package.present": False}), facts(proton_hides_intel=True),
                facts(**{"injection.plan": {"dx11": True}}), facts(last_run=hang_run()),
                facts(running=True, running_since=1.0), facts(**{"global.active": False}),
                facts(**{"settings.inject": False})]
    for rep in variants:
        lst, _tile = checks.build(rep, INPUTS, PATH)
    for rep in variants:
        assert len(checks.build(rep, INPUTS, PATH)[1]["compact"]) <= 36
