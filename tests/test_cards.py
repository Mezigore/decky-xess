"""The Games tab's data: games_overview (no game folder read) and game_card (the panel's report logic)."""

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


DLSS = dll("nvngx_dlss.dll", "3.7.10.0")
FSR2 = dll("ffx_fsr2_api_x64.dll", "2.2.0.0")
FSR31 = dll("amd_fidelityfx_dx12.dll", "3.1.1.0")


def test_the_path_names_only_the_inputs_the_game_has():
    on = {"inject": True}
    assert report.card(made_up([DLSS], settings=on))["path"] == "DLSS → XeSS 2.0.2"
    assert report.card(made_up([FSR2], settings=on))["path"] == "FSR → XeSS 2.0.2"
    assert report.card(made_up([DLSS, FSR2], settings=on))["path"] == "DLSS/FSR → XeSS 2.0.2"
    in_exe = dll("FSR 2 in Game.exe", in_exe=True, what="FSR 2, in the executable")
    assert report.card(made_up([in_exe], settings=on))["inputs"] == {"xess": None, "dlss": False, "fsr": "2", "fg": None}
    assert report.card(made_up([DLSS]))["path"] == "DLSS available"
    assert report.card(made_up([DLSS, FSR2]))["path"] == "DLSS/FSR available"
    assert report.card(made_up([]))["path"] == "No XeSS, DLSS or FSR"
    assert report.card(made_up([FSR31], settings={"fsr_xess": True}))["path"] == "FSR → XeSS 2.0.2"


def test_own_xess_frame_generation_and_inputs():
    own = made_up([dll("libxess.dll", "2.0.1.41"), DLSS, FSR31])
    c = report.card(own)
    assert c["path"] == "Own XeSS 2.0.1 → 2.0.2 · Automatic"
    assert c["inputs"] == {"xess": "2.0.1", "dlss": True, "fsr": "3.1", "fg": "fsr"}
    assert report.card({**own, "global": dict(GLOBAL_ON, config={"enabled": True, "xess_latest": False})})["path"] \
        == "Own XeSS 2.0.1"
    # the short forms alone would read "2.0.2 → 2.0.2" (The Alters, 2026-12-23)
    alters = made_up([dll("libxess.dll", "2.0.2.50")])
    assert report.card(alters)["path"] == "Own XeSS 2.0.2.50 → 2.0.2.68 · Automatic"
    assert alters["xess_latest"]["reason"] == "XeSS 2.0.2.68 can replace version 2.0.2.50."
    current = made_up([dll("libxess.dll", "2.0.2.68")])
    assert report.card(current)["path"] == "Own XeSS 2.0.2.68"
    assert current["xess_latest"] == {"allowed": False, "reason": "Already the newest XeSS (2.0.2.68).",
                                      "version": "2.0.2.68"}
    assert report.card(made_up([dll("libxess.dll", "2.1.0.20")]))["path"] == "Own XeSS 2.1.0"
    off = {**alters, "global": GLOBAL_OFF}   # not automatic: the game's own version, still told apart
    assert report.card(off)["path"] == "Own XeSS 2.0.2.50"
    assert report.card(made_up([dll("libxess.dll")]))["inputs"]["xess"] == "unknown"
    fg = made_up([FSR31], settings={"fg": 2})
    assert report.card(fg)["path"] == "FSR 3.1 → XeSS-FG 2×"
    assert "Frame generation 2×" in report.card(fg)["facts"]
    native_fg = made_up([dll("libxess_fg.dll", "2.0.0.0")], settings={"fg": 3})
    assert report.card(native_fg)["path"] == "XeSS-FG 3×"


def test_card_states_and_chips():
    def state_of(rep):
        c = report.card(rep)
        assert c["chip"] == report.CHIPS[c["state"]]
        return c["state"]
    gow = made_up([DLSS], settings={"inject": True, "overlay": True}, summary="active",
                  compat={"previous": "proton_11", "set": "proton_experimental", "set_name": "Proton Experimental"})
    assert state_of(gow) == "verified" and report.card(gow)["facts"] == ["Proton Experimental", "Overlay on"]
    assert "DX12 only" in report.card(made_up([dll("libxess.dll", "1.3.1.0")], xess_needs_dx12=True))["facts"]
    assert state_of(made_up([DLSS], settings={"inject": True})) == "ready"
    assert state_of(made_up([dll("libxess.dll", "1.3.1.0")], summary="unverified")) == "unverified"
    # a failed run (XeSS on DP4a, OptiScaler's FSR in place of XeSS) shows as failed, not as unverified
    assert state_of(made_up([DLSS], settings={"inject": True}, summary="failed")) == "failed"
    assert state_of(made_up([DLSS], summary="none")) == "off"   # replacement off
    assert state_of(made_up([dll("libxess.dll", "1.3.1.0")], g=GLOBAL_OFF, summary="blocked")) == "off"
    assert state_of(made_up([dll("libxess.dll", "1.3.1.0")], g=GLOBAL_OFF, settings={"xmx": True})) == "ready"
    assert state_of(made_up([], summary="none")) == "none"
    hunt = made_up([DLSS, FSR2], anticheat=["EasyAntiCheat"], summary="none")
    assert state_of(hunt) == "none" and report.card(hunt)["facts"] == ["Anti-cheat"]
    blocked = made_up([DLSS], settings={"inject": True}, g=GLOBAL_OFF, summary="blocked",
                      launch_block={"reason": "XMX is off.", "tip": "Switch on XMX for every game."})
    assert state_of(blocked) == "wont_start"
    restart = dict(GLOBAL_OFF, restart_needed=True, config={"enabled": True, "xess_latest": True})
    assert state_of(made_up([dll("libxess.dll", "1.3.1.0")], g=restart, summary="blocked")) == "off"
    assert report.card(made_up([dll("libxess.dll", "1.3.1.0")], g=GLOBAL_OFF, settings={"xmx": True}))["facts"] \
        == ["XMX for this game"]
    scan = made_up([], anticheat=["scan incomplete"], summary="none")
    assert report.card(scan)["path"] == "Game scan incomplete" and report.card(scan)["facts"] == ["Scan incomplete"]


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
    assert cyberpunk["card"] == report.card(cyberpunk)
    assert cyberpunk["card"]["state"] == "off" and cyberpunk["card"]["path"] == "Own XeSS 2.0.1"
    assert cyberpunk["card"]["inputs"] == {"xess": "2.0.1", "dlss": True, "fsr": "1.0", "fg": "fsr"}
    global_active(tree, ctx)
    ctx.invalidate()
    cyberpunk = report.game_report(ctx, 1091500, "")
    assert cyberpunk["card"]["path"] == "Own XeSS 2.0.1 → 2.0.2 · Automatic"
    plague = report.game_report(ctx, 1182900, "")
    assert plague["card"]["state"] == "off" and plague["card"]["path"] == "DLSS/FSR available"
    assert plague["card"]["inputs"] == {"xess": None, "dlss": True, "fsr": "2.1", "fg": None}
    arena = report.game_report(ctx, 9000001, "")
    assert arena["card"]["facts"] == ["Anti-cheat"] and arena["card"]["path"] == "Own XeSS 1.3.0"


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
    assert c["appid"] == 1182900 and c["state"] == "off" and len(scans) == 1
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
    # the setup files are not in the game folder: the launch helper would refuse
    assert c["state"] == "wont_start" and c["path"] == "DLSS/FSR → XeSS 2.0.2"
    for name in ("dxgi.dll", "OptiScaler.ini"):
        with open(os.path.join(folder, name), "w") as fh:
            fh.write("x")
    with open(os.path.join(tree.proton, shims.PROTON_IGDEXT), "wb") as fh:
        fh.write(b"MZ " + SHIM_MARK)
    ctx.invalidate()
    assert report.game_card(ctx, 1182900)["state"] != "wont_start"
    ctx.invalidate()
    assert report.game_card(ctx, 1182900, "")["state"] == "unverified"   # Steam says: no launch helper


def test_plugin_calls(tree):
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        return await p.games_overview(), await p.game_card(1091500), await p.game_card("x")
    overview, card, bad = asyncio.run(go())
    assert [e["name"] for e in overview][:2] == ["A Plague Tale: Requiem", "Cyberpunk 2077"]
    assert card["appid"] == 1091500 and card["chip"] and "error" in bad
    json.dumps(overview)   # plain data for the frontend
