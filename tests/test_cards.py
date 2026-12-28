"""The Games tab's data: games_overview (no game folder read), game_card (the panel's report logic) and the upscaler
path the Upscaler check names."""

import asyncio
import json
import os
import time

import pytest

from decky_xess import gamefiles, report, shims, state, verify
from decky_xess.package import SHIM_MARK
from test_main import load_plugin
from test_report import ctx_for, main_icd

GLOBAL_ON = {"active": True, "restart_needed": False, "config": {"enabled": True, "xess_latest": True},
             "check": {"ok": True}}
GLOBAL_OFF = {"active": False, "restart_needed": False, "config": {"enabled": False, "xess_latest": True},
              "check": None}


def dll(name, version=None, in_exe=False, what=None):
    family = gamefiles.UPSCALER_DLLS.get(name, ("fsr", ""))[0]
    return {"family": family, "name": name, "what": what or name, "path": name, "version": version,
            "product_version": version, "in_exe": in_exe}


def made_up(dlls=(), anticheat=(), settings=None, g=GLOBAL_ON, summary="ready", **extra):
    """A report as _populate leaves it, for the card functions alone."""
    names = {d["name"].lower() for d in dlls}
    fsr = bool(names & gamefiles.FSR_INPUTS) or any(d["in_exe"] for d in dlls)
    rep = {"appid": 1, "settings": dict(state.DEFAULT_SETTINGS, **(settings or {})), "global": g,
           "files": {"dlls": list(dlls), "anticheat": [{"name": a, "path": a} for a in anticheat]},
           "has_xess": bool(names & gamefiles.NATIVE), "has_fsr": fsr, "dlss_evidence": "nvngx_dlss.dll" in names,
           "fg": report.fg_route({"dlls": list(dlls)}), "xess_target": report.XESS_LATEST_BELOW,
           "xess_latest": report.xess_latest_check({"dlls": list(dlls), "anticheat": list(anticheat)}),
           "injection": {"tools": {"libxess": "2.0.2.68"}}, "summary": {"state": summary}, "launch_block": None}
    rep["has_dlss_fsr"] = rep["dlss_evidence"] or fsr
    rep.update(extra)
    return rep


def card(rep):
    """The path and inputs of a made-up report, as the Upscaler check and the card get them."""
    inputs = report.card_inputs(rep)
    return {"path": report.path_text(rep, inputs), "inputs": inputs}


DLSS = dll("nvngx_dlss.dll", "3.7.10.0")
FSR2 = dll("ffx_fsr2_api_x64.dll", "2.2.0.0")
FSR31 = dll("amd_fidelityfx_dx12.dll", "3.1.1.0")


def test_the_path_names_only_the_inputs_the_game_has():
    on = {"inject": True}
    assert card(made_up([DLSS], settings=on))["path"] == "DLSS → XeSS 2.0.2"
    assert card(made_up([FSR2], settings=on))["path"] == "FSR → XeSS 2.0.2"
    assert card(made_up([DLSS, FSR2], settings=on))["path"] == "DLSS/FSR → XeSS 2.0.2"
    in_exe = dll("FSR 2 in Game.exe", in_exe=True, what="FSR 2, in the executable")
    assert card(made_up([in_exe], settings=on))["inputs"] == {"xess": None, "dlss": False, "fsr": "2", "fg": None}
    assert card(made_up([DLSS]))["path"] == "DLSS available"
    assert card(made_up([DLSS, FSR2]))["path"] == "DLSS/FSR available"
    assert card(made_up([]))["path"] == "No XeSS, DLSS or FSR"
    assert card(made_up([FSR31], settings={"fsr_xess": True}))["path"] == "FSR → XeSS 2.0.2"


def test_own_xess_frame_generation_and_inputs():
    own = made_up([dll("libxess.dll", "2.0.1.41"), DLSS, FSR31])
    c = card(own)
    assert c["path"] == "Own XeSS 2.0.1 → 2.0.2 · Automatic"
    assert c["inputs"] == {"xess": "2.0.1", "dlss": True, "fsr": "3.1", "fg": "fsr"}
    assert card({**own, "global": dict(GLOBAL_ON, config={"enabled": True, "xess_latest": False})})["path"] \
        == "Own XeSS 2.0.1"
    # the short forms alone would read "2.0.2 → 2.0.2" (The Alters, 2026-12-23)
    alters = made_up([dll("libxess.dll", "2.0.2.50")])
    assert card(alters)["path"] == "Own XeSS 2.0.2.50 → 2.0.2.68 · Automatic"
    assert alters["xess_latest"]["reason"] == "XeSS 2.0.2.68 can replace version 2.0.2.50."
    current = made_up([dll("libxess.dll", "2.0.2.68")])
    assert card(current)["path"] == "Own XeSS 2.0.2.68"
    assert current["xess_latest"] == {"allowed": False, "reason": "Already the newest XeSS (2.0.2.68).",
                                      "version": "2.0.2.68"}
    assert card(made_up([dll("libxess.dll", "2.1.0.20")]))["path"] == "Own XeSS 2.1.0"
    off = {**alters, "global": GLOBAL_OFF}   # not automatic: the game's own version, still told apart
    assert card(off)["path"] == "Own XeSS 2.0.2.50"
    assert card(made_up([dll("libxess.dll")]))["inputs"]["xess"] == "unknown"
    fg = made_up([FSR31], settings={"fg": 2})
    assert card(fg)["path"] == "FSR 3.1 → XeSS-FG 2×"
    native_fg = made_up([dll("libxess_fg.dll", "2.0.0.0")], settings={"fg": 3})
    assert card(native_fg)["path"] == "XeSS-FG 3×"


def global_active(tree, ctx):
    """XMX for every game, active in Steam's environment, with the session check passed."""
    from decky_xess import globalmode
    f = globalmode.Files(ctx.paths)
    pkg = tree.package(ctx.paths.pkg_root)
    cfg = {"enabled": True, "pkg": pkg, "driver": {"kind": "system", "icd": None}, "xess_latest": True}
    globalmode.save_config(f, cfg)
    os.makedirs(os.path.join(ctx.proc, "100"), exist_ok=True)
    with open(os.path.join(ctx.proc, "100", "comm"), "w") as fh:
        fh.write("steam\n")
    env = globalmode.session_vars(f, globalmode.load_config(f), pkg, ctx.system_icd)
    with open(os.path.join(ctx.proc, "100", "environ"), "wb") as fh:
        fh.write(b"".join(("%s=%s" % kv).encode() + b"\0" for kv in env.items()))


def test_real_reports_carry_the_card(tree):
    ctx = ctx_for(tree, main_icd(tree))
    cyberpunk = report.game_report(ctx, 1091500, "")
    assert card(cyberpunk)["path"] == "Own XeSS 2.0.1"
    assert cyberpunk["card"] == {"appid": 1091500, "primary": "xmx", "state": "neutral",
                                 "compact": "Couldn't check Game Mode",
                                 "inputs": {"xess": "2.0.1", "dlss": True, "fsr": "1.0", "fg": "fsr"}}
    assert [r["id"] for r in cyberpunk["checklist"]] == ["driver", "xmx", "proton", "upscaler", "run"]
    global_active(tree, ctx)
    ctx.invalidate()
    cyberpunk = report.game_report(ctx, 1091500, "")
    assert card(cyberpunk)["path"] == "Own XeSS 2.0.1 → 2.0.2 · Automatic"
    # the card is the leading check, with its mark
    lead = next(r for r in cyberpunk["checklist"] if r["id"] == cyberpunk["card"]["primary"])
    assert cyberpunk["card"]["state"] == lead["state"] == "fail" and lead["action"] == "repair_proton"
    plague = report.game_report(ctx, 1182900, "")
    assert card(plague)["path"] == "DLSS/FSR available"
    assert plague["card"]["inputs"] == {"xess": None, "dlss": True, "fsr": "2.1", "fg": None}
    assert plague["checklist"][3]["text"] == "DLSS or FSR available. Replacement is off."
    arena = report.game_report(ctx, 9000001, "")
    assert card(arena)["path"] == "Own XeSS 1.3.0"
    assert arena["checklist"][3]["text"] == "Built-in XeSS · Choose XeSS in game."


@pytest.fixture
def no_folder_reads(tree, monkeypatch):
    """Fail on any read inside a game's folder; game_card may scan, through gamefiles.scan only."""
    games = [os.path.realpath(os.path.join(tree.steam, "steamapps", "common")),
             os.path.realpath(os.path.join(tree.sdcard, "steamapps", "common"))]
    seen = []

    def watch(fn):
        def wrapped(path=".", *a, **kw):
            p = os.path.realpath(os.fspath(path))
            if any(p.startswith(g + os.sep) for g in games):
                seen.append(p)
            return fn(path, *a, **kw)
        return wrapped
    for name in ("scandir", "listdir", "walk"):
        monkeypatch.setattr(os, name, watch(getattr(os, name)))
    scans = []
    real_scan = gamefiles.scan
    monkeypatch.setattr(gamefiles, "scan", lambda *a, **kw: scans.append(a[0]) or real_scan(*a, **kw))
    return seen, scans


def test_overview_reads_no_game_folder_and_sorts(tree, no_folder_reads):
    seen, scans = no_folder_reads
    ctx = ctx_for(tree, main_icd(tree))
    state.save_plugin_settings(ctx.paths, {"read_only": False, "last_played": 264710})
    state.save_game(ctx.paths, {"appid": 9000001, "settings": dict(state.DEFAULT_SETTINGS, overlay=True)})
    verify.save_result(ctx.paths, {"appid": 1182900, "status": "xmx", "time": 1798030240.0})
    out = report.games_overview(ctx)
    assert seen == [] and scans == []
    assert [e["appid"] for e in out] == [264710, 1182900, 9000001, 1091500]
    sub, plague, other = out[0], out[1], out[2]
    assert sub["last_played"] and sub["library"] == "external" and sub["card"] is None
    assert plague["last"] == {"status": "xmx", "time": 1798030240.0} and plague["library"] == "internal"
    assert other["plugin"] == {"xmx": False, "inject": False, "fg": 0, "fsr_xess": False, "overlay": True}
    assert not other["compat_record"] and out[3]["last"] is None and not out[3]["last_played"]

    rep = report.game_report(ctx, 1091500, "")   # the panel's report fills the cache
    assert scans == [rep["install_path"]]
    seen.clear()
    out = report.games_overview(ctx)
    assert seen == [] and len(scans) == 1
    assert next(e for e in out if e["appid"] == 1091500)["card"] == rep["card"]
    time.sleep(0.01)
    state.save_game(ctx.paths, {"appid": 1091500, "settings": dict(state.DEFAULT_SETTINGS, overlay=True)})
    assert next(e for e in report.games_overview(ctx) if e["appid"] == 1091500)["card"] is None


def test_game_card_scans_once_then_uses_the_cache(tree, no_folder_reads):
    _, scans = no_folder_reads
    ctx = ctx_for(tree, main_icd(tree))
    c = report.game_card(ctx, 1182900)
    assert c["appid"] == 1182900 and set(c) == {"appid", "primary", "state", "compact", "inputs"} and len(scans) == 1
    assert report.game_card(ctx, 1182900) == c and len(scans) == 1
    ctx.reports.clear()   # the panel's 3 s cache is gone; the card's key still matches
    assert report.game_card(ctx, 1182900) == c and len(scans) == 1
    ctx.invalidate()      # after a write
    assert report.game_card(ctx, 1182900) == c and len(scans) == 2
    assert report.game_card(ctx, 4000000)["error"]
    with pytest.raises(ValueError):
        report.game_card(ctx, "1182900")


def test_injection_with_the_plugins_launch_options(tree):
    """Without Steam's launch options, the ones the plugin confirmed decide whether its launch helper runs."""
    ctx = ctx_for(tree, main_icd(tree))
    global_active(tree, ctx)
    folder = os.path.realpath(os.path.join(tree.common, "APlagueTaleRequiem", "x64"))
    with open(os.path.join(folder, "APlagueTaleRequiem_x64.exe"), "wb") as fh:
        fh.write(b"MZ D3D12CreateDevice\0")
    s = dict(state.DEFAULT_SETTINGS, inject=True, inject_dir=folder, inject_exe="APlagueTaleRequiem_x64.exe",
             install_path=os.path.dirname(folder))
    applied = ctx.paths.wrapper + " %command%"
    state.save_game(ctx.paths, {"appid": 1182900, "settings": s, "options": {"applied": applied}})
    state.write_conf(ctx.paths, 1182900, s, ctx.paths.pkg_dir())
    c = report.game_card(ctx, 1182900)
    # the launch helper would refuse for Proton's own igdext64.dll first: the Proton check leads
    assert (c["primary"], c["state"], c["compact"]) == ("proton", "fail", "Proton needs XMX setup")
    with open(os.path.join(tree.proton, shims.PROTON_IGDEXT), "wb") as fh:
        fh.write(b"MZ " + SHIM_MARK)
    ctx.invalidate()
    # then for the setup files missing from the game folder: the Upscaler check owns it
    c = report.game_card(ctx, 1182900)
    assert (c["primary"], c["state"], c["compact"]) == ("upscaler", "fail", "OptiScaler files missing")
    for name in ("dxgi.dll", "OptiScaler.ini"):
        with open(os.path.join(folder, name), "w") as fh:
            fh.write("x")
    ctx.invalidate()
    # files the plugin's manifest doesn't list are someone else's
    assert report.game_card(ctx, 1182900)["compact"] == "Another tool in the game folder"
    ctx.invalidate()
    # Steam says: no launch helper
    assert report.game_card(ctx, 1182900, "")["compact"] == "Launch options miss the plugin"


def test_plugin_calls(tree):
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        return await p.games_overview(), await p.game_card(1091500), await p.game_card("x")
    overview, card, bad = asyncio.run(go())
    assert [e["name"] for e in overview][:2] == ["A Plague Tale: Requiem", "Cyberpunk 2077"]
    assert card["appid"] == 1091500 and card["compact"] and card["state"] in ("pass", "fail", "neutral", "pending")
    assert "error" in bad
    json.dumps(overview)   # plain data for the frontend
