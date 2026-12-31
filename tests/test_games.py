import os
import time
from pathlib import Path

import pytest

from decky_xess import cleanup, games, installer, optiscaler, report, runs, shims, state, verify
from test_installer import WRAPPER
from test_launchopts import PLAGUE
from test_report import write_run


@pytest.fixture
def ctx(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    os.makedirs(os.path.join(tree.root, "proc"))
    c = report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0xb082"), system_icd=sysicd,
                       proc=os.path.join(tree.root, "proc"), kernel_log=lambda start, end: [])
    tree.package(c.paths.pkg_root)
    return c


def writes_on(ctx):
    state.save_plugin_settings(ctx.paths, {"read_only": False})


def test_read_only_mode_refuses(ctx):
    state.save_plugin_settings(ctx.paths, {"read_only": True})
    with pytest.raises(games.WriteRefused, match="read-only"):
        games.enable(ctx, 1091500, "", {}, WRAPPER)
    with pytest.raises(games.WriteRefused, match="read-only"):
        games.setup_package(ctx, WRAPPER)
    with pytest.raises(games.WriteRefused, match="read-only"):
        games.set_overlay(ctx, 1091500, "", True, WRAPPER)
    assert not os.path.exists(ctx.paths.manifest)


def test_enable_confirm_disable(ctx, tree):
    writes_on(ctx)
    main = tree.icd("intel_icd.x86_64.json", "mesa-main/lib64/libvulkan_intel.so",
                    "Mesa 27.0.0-devel (git-c3d4571baa)", where="mesa-main/icd.d")
    orig = "VK_DRIVER_FILES=%s %%command%% --launcher-skip -skipStartScreen" % main
    res = games.enable(ctx, 1091500, orig, {"fg": 3, "xess_latest": True}, WRAPPER)
    assert res["changed"] and res["options"] == (
        "VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s %s %%command%% --launcher-skip -skipStartScreen"
        % (main, main, ctx.paths.wrapper))
    assert os.access(ctx.paths.wrapper, os.X_OK)
    assert shims.proton_state(tree.proton, ctx.paths.pkg_dir())["igdext"] == "shim"
    assert shims.prefix_state(tree.compatdata(1091500))["shim"]
    c = state.read_conf(state.conf_path(ctx.paths, 1091500))
    assert c == {"XMX": "1", "PKG": ctx.paths.pkg_dir(), "XESS_FG": "3", "XESS": "latest", "FSR": "", "INJECT": "0",
                 "INJECT_DIR": "", "REQUIRE_XMX": "1", "OVERLAY": "0"}
    assert games.enabled_games(ctx) == [1091500]

    assert games.confirm(ctx, 1091500, orig)["ok"] is False      # Steam did not take it
    assert games.confirm(ctx, 1091500, res["options"])["ok"] is True
    st = state.load_game(ctx.paths, 1091500)
    assert st["options"]["applied"] == res["options"] and st["options"]["original"] == orig

    with pytest.raises(games.WriteRefused, match="close the game"):
        games.disable(ctx, 1091500, res["options"], running=True)
    with pytest.raises(games.WriteRefused, match="frame generation"):
        games.disable(ctx, 1091500, res["options"])
    games.set_frame_generation(ctx, 1091500, res["options"], 0, WRAPPER)
    off = games.disable(ctx, 1091500, res["options"])
    assert off["options"] == orig
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["XMX"] == "0"
    assert games.confirm(ctx, 1091500, orig)["ok"] is True
    assert games.enabled_games(ctx) == [] and not os.path.exists(state.conf_path(ctx.paths, 1091500))

    out = games.remove_package(ctx)
    assert out["log"] and shims.proton_state(tree.proton)["igdext"] == "stock"


def test_plague_tale_string_survives(ctx):
    writes_on(ctx)
    res = games.enable(ctx, 1182900, PLAGUE.replace("/home/david/mesa-main-c3d4571/share/vulkan/icd.d/"
                                                    "intel_icd.x86_64.json", ctx.system_icd), {}, WRAPPER)
    games.confirm(ctx, 1182900, res["options"])
    edited = res["options"] + " -windowed"
    off = games.disable(ctx, 1182900, edited)
    assert off["options"] == PLAGUE.replace("/home/david/mesa-main-c3d4571/share/vulkan/icd.d/"
                                            "intel_icd.x86_64.json", ctx.system_icd) + " -windowed"


def test_refusals(ctx, tree):
    writes_on(ctx)
    with pytest.raises(games.WriteRefused, match="newer XeSS"):
        games.enable(ctx, 9000001, "", {"xess_latest": True}, WRAPPER)   # anti-cheat
    with pytest.raises(games.WriteRefused, match="xmx-stock.sh"):
        games.enable(ctx, 1091500, "/x/xmx-stock.sh %command%", {}, WRAPPER)
    with pytest.raises(ValueError, match="at most 4x"):
        games.enable(ctx, 1091500, "", {"fg": 5}, WRAPPER)
    old = tree.icd("intel_icd.x86_64.json", "old/libvulkan_intel.so", "Mesa 25.3.1", where="old")
    with pytest.raises(games.WriteRefused, match="XMX not available with Mesa 25.3.1"):
        games.enable(ctx, 1091500, "VK_DRIVER_FILES=%s %%command%%" % old, {}, WRAPPER)
    with pytest.raises(games.WriteRefused, match="not installed"):
        games.enable(ctx, 4000000, "", {}, WRAPPER)
    assert not os.path.exists(ctx.paths.manifest)   # nothing was touched


def test_remove_package_waits_for_games(ctx):
    writes_on(ctx)
    games.enable(ctx, 1091500, "", {}, WRAPPER)
    with pytest.raises(games.WriteRefused, match="1091500"):
        games.remove_package(ctx)


def test_refused_edit_precedes_files_and_downloads(ctx, tree):
    from test_optiscaler import plague
    plague(tree)
    bad = "xmx-stock.sh %command%"
    for appid in (1091500, 1182900):
        st = state.load_game(ctx.paths, appid)
        st["settings"]["xmx"] = True
        state.save_game(ctx.paths, st)
    with pytest.raises(games.WriteRefused, match="xmx-stock"):
        games.enable_inject(ctx, 1182900, bad, {}, WRAPPER)
    with pytest.raises(games.WriteRefused, match="xmx-stock"):
        games.set_frame_generation(ctx, 1091500, bad, 3, WRAPPER)
    with pytest.raises(games.WriteRefused, match="xmx-stock"):
        games.set_overlay(ctx, 1091500, bad, True, WRAPPER)
    assert not os.path.exists(ctx.paths.bin) and not os.path.exists(ctx.paths.manifest)


def test_failed_injection_undo_only_new_actions(ctx, tree, tmp_path, monkeypatch):
    from test_optiscaler import plague, tools
    tools(tree, tmp_path)
    d = os.path.join(plague(tree), "x64")
    on = games.enable(ctx, 1182900, "", {}, WRAPPER)
    games.confirm(ctx, 1182900, on["options"])
    before = installer.Manifest(ctx.paths.manifest).actions
    original = installer.put_file

    def fail(src, *args, **kw):
        if src.endswith("libxess.dll"):
            assert os.path.isfile(os.path.join(d, "dxgi.dll"))
            raise OSError("disk full")
        return original(src, *args, **kw)

    monkeypatch.setattr(installer, "put_file", fail)
    with pytest.raises(games.WriteRefused, match="disk full"):
        games.enable_inject(ctx, 1182900, on["options"], {}, WRAPPER)
    assert not os.path.exists(os.path.join(d, "dxgi.dll"))
    assert not os.path.exists(os.path.join(d, "OptiScaler.ini"))
    assert installer.Manifest(ctx.paths.manifest).actions == before
    assert state.read_conf(state.conf_path(ctx.paths, 1182900))["INJECT"] == "0"


@pytest.fixture
def injected(ctx, tree, tmp_path):
    from test_optiscaler import plague, tools
    tools(tree, tmp_path)
    root = Path(plague(tree))
    (root / "x64/HorizonZeroDawn.exe").write_bytes(b"MZ")
    (root / "x64/GoW.exe").write_bytes(b"MZ")
    (root / "Other.exe").write_bytes(b"MZ")
    bridge = Path(ctx.paths.pkg_dir()) / "dx11bridge/libxess_dx11.dll"
    bridge.parent.mkdir()
    bridge.write_bytes(b"bridge")
    on = games.enable(ctx, 1182900, "-keep", {}, WRAPPER)
    games.confirm(ctx, 1182900, on["options"])
    games.remember_compat(ctx, 1182900, "proton_11", "proton_experimental")
    opts = {"exe_dir": "x64", "exe": "HorizonZeroDawn.exe"}
    r = report.game_report(ctx, 1182900, on["options"], choice=opts)
    assert r["injection"]["plan"]["spoof"] and r["injection"]["plan"]["api"] == "dx12"
    opts["stamp"] = r["injection"]["selected"]["stamp"]
    games.check_inject(ctx, 1182900, on["options"], opts)
    games.enable_inject(ctx, 1182900, on["options"], opts, WRAPPER)
    return root


def test_reconfigure_executable_and_options_in_place(ctx, injected):
    d = injected / "x64"
    ini = d / "OptiScaler.ini"
    prev = state.load_game(ctx.paths, 1182900)
    assert "Dxgi=true" in ini.read_text() and (d / "plugins/OptiPatcher.asi").exists()
    ini.write_text(ini.read_text() + "\n; from the menu\n")
    games.reconfigure_inject(ctx, 1182900, {"spoof": False, "optipatcher": False})
    assert "Dxgi=false" in ini.read_text() and "LoadAsiPlugins=false" in ini.read_text()
    assert "from the menu" in ini.read_text() and not (d / "plugins").exists()
    games.reconfigure_inject(ctx, 1182900, {"exe_dir": "x64", "exe": "GoW.exe"})
    assert "Dx11Upscaler=xess" in ini.read_text() and (d / "libxess_dx11.dll").exists()
    r = report.game_report(ctx, 1182900, prev["options"]["applied"])
    assert r["injection"]["selected"]["exe"] == "GoW.exe" and r["injection"]["plan"]["api"] == "dx11"
    games.reconfigure_inject(ctx, 1182900, {"exe_dir": "x64", "exe": "APlagueTaleRequiem_x64.exe"})
    assert not (d / "libxess_dx11.dll").exists() and not (d / "fakenvapi.dll").exists()
    games.reconfigure_inject(ctx, 1182900, {"exe_dir": "", "exe": "Other.exe", "optipatcher": True})
    assert not ini.exists() and not (d / "dxgi.dll").exists() and (injected / "plugins/OptiPatcher.asi").exists()
    after = state.load_game(ctx.paths, 1182900)
    assert after["settings"]["inject"] and after["settings"]["inject_dir"] == str(injected)
    assert after["options"] == prev["options"] and after["compat"] == prev["compat"]
    games.disable_inject(ctx, 1182900, prev["options"]["applied"])
    assert not (injected / "dxgi.dll").exists() and not (injected / "plugins").exists()


@pytest.mark.parametrize("opts", [{"exe_dir": "", "exe": "Other.exe"}, {"spoof": False, "optipatcher": False}])
def test_reconfigure_rollback(ctx, injected, monkeypatch, opts):
    def snapshot():
        return ({str(p): p.read_bytes() for p in injected.rglob("*") if p.is_file()},
                state.load_game(ctx.paths, 1182900), state.read_conf(state.conf_path(ctx.paths, 1182900)),
                installer.Manifest(ctx.paths.manifest).actions)
    before = snapshot()

    def fail(*args):
        raise OSError("save failed")

    monkeypatch.setattr(state, "save_game", fail)
    with pytest.raises(games.WriteRefused, match="save failed"):
        games.reconfigure_inject(ctx, 1182900, opts)
    assert snapshot() == before


def test_dx11_fallback_reported_and_reapply_adds_the_bridge(ctx, injected, tree, monkeypatch):
    """Alone in the Dark (2026-12-28): judged DX12 only, it ran DirectX 11 and OptiScaler used FSR 2.2."""
    from test_optiscaler import ALONE_IN_THE_DARK, NO_FEATURE, UE4, XESS_DX11
    d = injected / "x64"
    exe = d / "AloneInTheDark-Win64-Shipping.exe"
    exe.write_bytes(UE4)
    ini = d / "OptiScaler.ini"
    options = state.load_game(ctx.paths, 1182900)["options"]["applied"]
    # an injection made before both APIs: DirectX 12 only
    monkeypatch.setitem(optiscaler.PROFILES, exe.name.lower(), {"api": "dx12"})
    games.reconfigure_inject(ctx, 1182900, {"exe_dir": "x64", "exe": exe.name, "spoof": False})
    assert not (d / "libxess_dx11.dll").exists()
    assert optiscaler.ini_value(ini.read_text(), "Upscalers", "Dx11Upscaler") != "xess"

    kdir = Path(tree.compatdata(1182900)) / "pfx/drive_c/igdext_kernels"
    kdir.mkdir(parents=True, exist_ok=True)

    def run(log, canary=True):
        since = time.time() - 60
        runs.launch_check(ctx, 1182900, options, since)
        (d / "OptiScaler.log").write_text(log)
        (kdir / "anv_canary").unlink(missing_ok=True)
        if canary:   # the layer answered XeSS's self-test: XeSS loaded, used or not
            (kdir / "anv_canary").write_text("x")
        return runs.run_result(ctx, 1182900, since, since + 30)

    def rows():
        return {r["id"]: r for r in report.game_report(ctx, 1182900, options)["checklist"]}

    r = run(ALONE_IN_THE_DARK)
    assert r["status"] == "fallback" and not r["used"]
    assert r["text"] == "OptiScaler used FSR 2.2, not XeSS (DirectX 11 without the bridge)"
    assert r["fallback"] == {"name": "fsr22", "label": "FSR 2.2", "reason": "bridge"}
    assert (r["api"], r["planned_api"]) == ("dx11", "dx12")
    assert r["notice"] == {"title": "FSR 2.2 ran, not XeSS", "body": "DX11 bridge missing. Repair replacement.",
                           "critical": True}
    rep = report.game_report(ctx, 1182900, options)
    assert rep["last_run"]["status"] == "fallback"
    assert rep["injection"]["plan"]["api_text"] == "DX12" and not rep["injection"]["bridge"]
    # the run proved DirectX 11: the guessed DX12-only plan doesn't erase it; one repair, in the Upscaler check
    c = {r["id"]: r for r in rep["checklist"]}
    assert (c["upscaler"]["text"], c["upscaler"]["action"]) == ("The DirectX 11 bridge is missing from this game.",
                                                                "repair_replacement")
    assert c["run"] == {"id": "run", "state": "fail", "text": "OptiScaler used FSR 2.2, not XeSS.",
                        "detail": "Game ran in DX11; setup was DX12 only.", "action": None}
    assert rep["card"]["primary"] == "upscaler" and rep["card"]["compact"] == "DX11 bridge missing"
    r = run(XESS_DX11)
    assert r["status"] == "xmx" and r["used"] and r["fallback"] is None
    assert run(NO_FEATURE)["status"] == "xmx" and not run(NO_FEATURE)["used"]
    assert run(NO_FEATURE, canary=False)["status"] == "not_used"
    run(ALONE_IN_THE_DARK)

    # reapplying brings it up to the plan for both APIs, the bridge included
    monkeypatch.delitem(optiscaler.PROFILES, exe.name.lower())
    games.reconfigure_inject(ctx, 1182900, {})
    text = ini.read_text()
    assert optiscaler.ini_value(text, "Upscalers", "Dx11Upscaler") == "xess"
    assert optiscaler.ini_value(text, "Upscalers", "Dx12Upscaler") == "xess"
    assert (d / "libxess_dx11.dll").read_bytes() == b"bridge"
    rep = report.game_report(ctx, 1182900, options)
    assert rep["injection"]["plan"]["api"] == "dx11+dx12" and rep["injection"]["plan"]["api_text"] == "DX11 + DX12"
    c = {r["id"]: r for r in rep["checklist"]}
    assert rep["injection"]["bridge"] and c["upscaler"]["state"] == "pass"
    # the failed run stays, dated, until the next one; no second repair prompt
    assert c["run"]["state"] == "fail" and c["run"]["action"] is None
    assert c["run"]["detail"].endswith("Setup changed. Run again to check.")
    assert (rep["card"]["primary"], rep["card"]["compact"]) == ("run", "Changes saved. Run again to check.")
    # with the bridge in place a DX11 fallback names the bridge that did not load
    r = run(ALONE_IN_THE_DARK)
    assert r["text"] == "OptiScaler used FSR 2.2, not XeSS (the DirectX 11 bridge did not load)"
    assert r["notice"]["body"] == "Open XeSS to check this run."
    c = rows()
    assert (c["run"]["text"], c["run"]["detail"], c["run"]["action"]) == (
        "OptiScaler used FSR 2.2, not XeSS.", "DirectX 11 bridge didn't load.", "repair_replacement")
    games.disable_inject(ctx, 1182900, options)
    assert not (d / "libxess_dx11.dll").exists()


def test_repair_replacement_keeps_a_dx11_run_over_a_dx12_guess(ctx, injected, tree, monkeypatch):
    """Alone in the Dark (2026-12-28): set up for DX12 only, the run used DirectX 11. Repair replacement (the
    guarded reconfigure_inject) puts the bridge in and sets Dx11Upscaler=xess on that run's evidence, also while
    the executable is still guessed DX12 only; DX12 stays set to XeSS."""
    from test_optiscaler import ALONE_IN_THE_DARK, UE4
    d = injected / "x64"
    exe = d / "AloneInTheDark-Win64-Shipping.exe"
    exe.write_bytes(UE4)
    ini = d / "OptiScaler.ini"
    options = state.load_game(ctx.paths, 1182900)["options"]["applied"]
    monkeypatch.setitem(optiscaler.PROFILES, exe.name.lower(), {"api": "dx12"})   # the DX12-only guess
    games.reconfigure_inject(ctx, 1182900, {"exe_dir": "x64", "exe": exe.name, "spoof": False})
    assert not (d / "libxess_dx11.dll").exists()
    games.reconfigure_inject(ctx, 1182900, {})          # without a run: nothing to add
    assert not (d / "libxess_dx11.dll").exists()

    since = time.time() - 60
    runs.launch_check(ctx, 1182900, options, since)
    (d / "OptiScaler.log").write_text(ALONE_IN_THE_DARK)
    r = runs.run_result(ctx, 1182900, since, since + 30)
    assert (r["status"], r["api"], r["planned_api"]) == ("fallback", "dx11", "dx12")
    rep = report.game_report(ctx, 1182900, options)
    assert rep["injection"]["plan"]["api"] == "dx12"     # the guess as it is ...
    up = {c["id"]: c for c in rep["checklist"]}["upscaler"]
    assert (up["text"], up["action"]) == ("The DirectX 11 bridge is missing from this game.", "repair_replacement")

    # ... and Repair replacement on the run's evidence
    assert games.reconfigure_inject(ctx, 1182900, {}) == {"ok": True}
    text = ini.read_text()
    assert optiscaler.ini_value(text, "Upscalers", "Dx11Upscaler") == "xess"
    assert optiscaler.ini_value(text, "Upscalers", "Dx12Upscaler") == "xess"
    assert (d / "libxess_dx11.dll").read_bytes() == b"bridge"
    m = installer.Manifest(ctx.paths.manifest)
    assert str(d / "libxess_dx11.dll") in [a["path"] for a in m.scoped(optiscaler.scope(1182900))]
    st = state.load_game(ctx.paths, 1182900)
    assert st["options"]["applied"] == options and st["settings"]["inject_exe"] == exe.name   # Steam's untouched
    rep = report.game_report(ctx, 1182900, options)
    assert {c["id"]: c for c in rep["checklist"]}["upscaler"]["state"] == "pass"
    # a later repair under the same guess keeps the bridge (prune doesn't take it out again)
    games.reconfigure_inject(ctx, 1182900, {})
    assert (d / "libxess_dx11.dll").exists()
    assert optiscaler.ini_value(ini.read_text(), "Upscalers", "Dx11Upscaler") == "xess"


def test_spoofing_without_fakenvapi_is_reported_and_repaired(ctx, injected, monkeypatch):
    """Alone in the Dark (2026-12-31): spoofed by the user's choice, its Streamline executable got no fakenvapi
    and it loaded nvapi64.dll about 800 times a second (3.9 fps). An injection made so is a failed Upscaler check;
    Repair replacement adds fakenvapi. A fakenvapi copied by hand (as nvapi64.dll) is another tool's."""
    from test_optiscaler import UE4
    d = injected / "x64"
    exe = d / "AloneInTheDark-Win64-Shipping.exe"
    exe.write_bytes(UE4 + b"sl.interposer.dll\0nvapi64.dll\0")
    options = state.load_game(ctx.paths, 1182900)["options"]["applied"]
    with monkeypatch.context() as old:   # the plugin before 0.1.1
        old.setattr(optiscaler, "needs_fakenvapi", lambda plan: bool(plan.get("fakenvapi")))
        games.reconfigure_inject(ctx, 1182900, {"exe_dir": "x64", "exe": exe.name, "spoof": True})
    assert "Dxgi=true" in (d / "OptiScaler.ini").read_text() and not (d / "fakenvapi.dll").exists()

    def upscaler():
        return {r["id"]: r for r in report.game_report(ctx, 1182900, options, fresh=True)["checklist"]}["upscaler"]
    assert (upscaler()["text"], upscaler()["action"]) == ("OptiScaler files are missing from this game.",
                                                          "repair_replacement")
    from decky_xess import inventory
    game = inventory.overview(ctx, 1182900, options, None)["game"]
    assert {(os.path.basename(f["path"]), f["state"]) for f in game["files"] if f["kind"] == "required"} == {
        ("fakenvapi.dll", "missing"), ("fakenvapi.ini", "missing")}

    (d / "nvapi64.dll").write_bytes(b"MZ fakenvapi")
    (d / "fakenvapi.ini").write_text("[fakenvapi]\n")
    assert upscaler()["text"] == "Another tool is using this game folder."
    with pytest.raises(games.WriteRefused, match="Another tool.*fakenvapi.ini, nvapi64.dll"):
        games.reconfigure_inject(ctx, 1182900, {})
    (d / "nvapi64.dll").unlink()
    (d / "fakenvapi.ini").unlink()

    games.reconfigure_inject(ctx, 1182900, {})   # Repair replacement: spoofing kept, fakenvapi added
    assert "Dxgi=true" in (d / "OptiScaler.ini").read_text()
    assert (d / "fakenvapi.dll").read_bytes() == b"MZ fakenvapi" and (d / "fakenvapi.ini").exists()
    assert upscaler()["state"] == "pass"
    games.disable_inject(ctx, 1182900, options)
    assert not (d / "fakenvapi.dll").exists() and not (d / "fakenvapi.ini").exists()


def test_enable_refuses_a_stale_executable(ctx, tree):
    from test_optiscaler import plague
    d = Path(plague(tree))
    on = games.enable(ctx, 1182900, "", {}, WRAPPER)
    games.confirm(ctx, 1182900, on["options"])
    c = report.game_report(ctx, 1182900, "")["injection"]["selected"]
    opts = {"exe_dir": c["dir"], "exe": c["exe"], "stamp": c["stamp"]}
    (d / c["dir"] / c["exe"]).write_bytes(b"updated")
    for choice in (opts, {"exe_dir": "x64"}, {"exe_dir": "x64", "exe": "Gone.exe"}):
        with pytest.raises(games.WriteRefused, match="executable changed"):
            games.enable_inject(ctx, 1182900, on["options"], choice, WRAPPER)
    assert not (d / "x64/dxgi.dll").exists()


def test_save_failure_restores_conf_and_shims(ctx, tree, monkeypatch):
    games.set_overlay(ctx, 1091500, "", True, WRAPPER)
    conf = state.conf_path(ctx.paths, 1091500)
    old = open(conf).read()

    def fail(*args):
        raise OSError("save failed")

    monkeypatch.setattr(state, "save_game", fail)
    with pytest.raises(games.WriteRefused, match="save failed"):
        games.enable(ctx, 1091500, "", {}, WRAPPER)
    assert open(conf).read() == old and not installer.Manifest(ctx.paths.manifest).actions
    assert shims.proton_state(tree.proton)["igdext"] == "stock"


def test_retry_preserves_edits_and_finishes_unchanged_removal(ctx):
    on = games.set_overlay(ctx, 1091500, "-a", True, WRAPPER)
    assert report.game_report(ctx, 1091500, "-a")["pending_options"] == {
        "kind": "on", "expected": on["options"], "owner": "wrapper"}
    retry = games.retry_pending(ctx, 1091500, "-b")
    assert retry["changed"] and retry["options"].endswith(" -b")
    assert not games.retry_pending(ctx, 1091500, retry["options"])["changed"]
    off = games.set_overlay(ctx, 1091500, retry["options"], False, WRAPPER)
    assert off["options"] == "-b"
    assert games.retry_pending(ctx, 1091500, retry["options"] + " -c")["options"] == "-b -c"
    assert games.confirm(ctx, 1091500, "-b -c")["ok"]
    games.set_overlay(ctx, 1091500, "", True, WRAPPER)
    assert not games.set_overlay(ctx, 1091500, "%command% -new", False, WRAPPER)["changed"]
    assert not games.enabled_games(ctx) and not os.path.exists(state.conf_path(ctx.paths, 1091500))


def test_anticheat_blocks_fsr_and_injection(ctx, tree):
    games.enable(ctx, 1091500, "", {}, WRAPPER)
    os.makedirs(os.path.join(tree.common, "Cyberpunk 2077", "EasyAntiCheat"))
    with pytest.raises(games.WriteRefused, match="EasyAntiCheat.*FSR replacement"):
        games.set_frame_generation(ctx, 1091500, "", 3, WRAPPER)
    with pytest.raises(games.WriteRefused, match="EasyAntiCheat.*DLL injection"):
        games.enable_inject(ctx, 1091500, "", {}, WRAPPER)
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["FSR"] == ""


def test_update_settings(ctx):
    writes_on(ctx)
    res = games.enable(ctx, 1091500, "", {}, WRAPPER)
    games.confirm(ctx, 1091500, res["options"])
    s = games.update_settings(ctx, 1091500, {"fg": 2, "xess_latest": True}, res["options"])
    assert s == dict(state.DEFAULT_SETTINGS, xmx=True, fg=2, xess_latest=True)
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["XESS_FG"] == "2"
    with pytest.raises(games.WriteRefused):
        games.update_settings(ctx, 9000001, {"xess_latest": True}, "")


def test_newer_xess_saved_before_per_game_setup(ctx):
    games.update_settings(ctx, 1091500, {"xess_latest": True}, "")
    r = report.game_report(ctx, 1091500, "")
    assert r["settings"]["xess_latest"] and r["xess_target"] == "2.0.2.68"
    games.enable(ctx, 1091500, "", {}, WRAPPER)
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["XESS"] == "latest"


def test_enable_uses_selected_proton_or_refuses(ctx, tree):
    other = os.path.join(tree.common, "Proton 11.0")
    dll = os.path.join(other, shims.PROTON_IGDEXT)
    os.makedirs(os.path.dirname(dll))
    open(dll, "w").close()
    open(os.path.join(other, "proton"), "w").close()
    res = games.enable(ctx, 1091500, "", {}, WRAPPER, compat_tool="proton_11")
    assert shims.is_shim(dll) and shims.proton_state(tree.proton)["igdext"] == "stock"
    rep = report.game_report(ctx, 1091500, res["options"], compat_tool="proton_experimental")
    # the launch helper would refuse: the Proton check leads with its repair
    assert rep["card"]["primary"] == "proton" and rep["checklist"][2]["action"] == "repair_proton"
    assert rep["checklist"][2]["text"] == "Proton Experimental needs XMX setup again."
    rep = report.game_report(ctx, 1091500, res["options"], compat_tool="proton_99")
    assert rep["proton_files"] is None and rep["checklist"][2]["state"] == "fail"
    assert rep["checklist"][2]["action"] == "experimental" and rep["checklist"][2]["text"].endswith("isn't installed.")
    with pytest.raises(games.WriteRefused, match="not installed"):
        games.enable(ctx, 1091500, "", {"compat_tool": "proton_99"}, WRAPPER)
    assert shims.proton_state(tree.proton)["igdext"] == "stock"


def test_injection_and_frame_generation_exclude_each_other(ctx):
    st = state.load_game(ctx.paths, 1091500)
    st["settings"].update(inject=True, xmx=True)
    state.save_game(ctx.paths, st)
    with pytest.raises(games.WriteRefused, match="switch off XeSS in place"):
        games.set_frame_generation(ctx, 1091500, "", 2, WRAPPER)
    with pytest.raises(games.WriteRefused, match="switch off XeSS in place"):
        games.update_settings(ctx, 1091500, {"fg": 3}, "")
    games.set_frame_generation(ctx, 1091500, "", 0, WRAPPER)
    st["settings"].update(inject=False, fg=3)
    state.save_game(ctx.paths, st)
    with pytest.raises(games.WriteRefused, match="switch off the frame generation"):
        games.enable_inject(ctx, 1091500, "", {}, WRAPPER)
    assert not os.path.exists(ctx.paths.manifest)


def test_fsr_replacement_expects_xmx_without_native_xess(ctx, tree):
    os.unlink(os.path.join(tree.common, "Cyberpunk 2077/bin/x64/libxess.dll"))
    res = games.enable(ctx, 1091500, "", {"fg": 3, "fsr_xess": True}, WRAPPER)
    rep = report.game_report(ctx, 1091500, res["options"])
    assert rep["checklist"][3]["text"] == "Steam hasn't confirmed the launch options."
    games.confirm(ctx, 1091500, res["options"])
    rep = report.game_report(ctx, 1091500, res["options"])
    assert not rep["has_xess"]
    # FSR 3.1.0 to 3.1.3 in one DLL: AMD's loader has to be fetched first
    assert (rep["checklist"][3]["text"], rep["checklist"][3]["action"]) == ("The FidelityFX loader is missing.",
                                                                            "repair:ffx")
    loader = os.path.join(ctx.paths.pkg_dir(), "ffx", "amd_fidelityfx_loader_dx12.dll")
    os.makedirs(os.path.dirname(loader))
    open(loader, "w").close()
    rep = report.game_report(ctx, 1091500, res["options"], fresh=True)
    assert rep["checklist"][3]["state"] == "pass" and rep["checklist"][3]["text"] == \
        "Choose FSR and frame generation in game."
    assert runs.launch_check(ctx, 1091500, res["options"])["expects"]
    assert runs.run_result(ctx, 1091500, 1.0)["expects"]


def test_result_persists_without_wrapper_until_next_launch(ctx, tree):
    cd = tree.compatdata(1091500)
    kdir = os.path.join(cd, "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir)
    canary = os.path.join(kdir, "anv_canary")
    open(canary, "w").close()
    result = runs.run_result(ctx, 1091500, time.time() - 10)
    assert result["status"] == "xmx" and result["first_after_change"]
    # the reply also carries the notice; the record is the rest
    assert result.pop("notice") == {"title": "XMX available", "body": "XeSS use wasn't confirmed.", "critical": False}
    assert result.pop("offer_main") is False
    os.unlink(canary)
    assert report.game_report(ctx, 1091500, "")["last_run"] == result
    assert report.game_report(ctx, 1182900, "")["last_run"]["status"] == "never"
    again = runs.run_result(ctx, 1091500, time.time())
    assert again["status"] == "no_canary" and not again["first_after_change"]
    write_run(ctx.paths, 1091500, again["time"] + 1, "refused: no compiler")
    assert report.game_report(ctx, 1091500, "")["last_run"]["status"] == "refused"
    os.unlink(os.path.join(tree.steam, "steamapps/appmanifest_1091500.acf"))
    cleanup.forget_uninstalled(ctx, 1091500)
    assert not os.path.exists(verify.result_path(ctx.paths, 1091500))


def test_first_run_after_a_settings_change(ctx):
    games.enable(ctx, 1091500, "", {}, WRAPPER)
    first = runs.run_result(ctx, 1091500, time.time())
    assert first["settings_updated"] == state.load_game(ctx.paths, 1091500)["updated"]
    assert first["first_after_change"]
    start = time.time()
    games.update_settings(ctx, 1091500, {"xess_latest": True}, "")
    assert not runs.run_result(ctx, 1091500, start)["first_after_change"]
    assert runs.run_result(ctx, 1091500, time.time())["first_after_change"]
    assert not runs.run_result(ctx, 1091500, time.time())["first_after_change"]


def test_read_only_run_does_not_write(ctx):
    state.save_plugin_settings(ctx.paths, {"read_only": True})
    assert runs.run_result(ctx, 1091500, time.time())["expects"]
    assert not os.path.exists(ctx.paths.runs)


def test_settings_and_results_are_private(ctx):
    writes_on(ctx)
    games.enable(ctx, 1091500, "PRIVATE=value %command%", {}, WRAPPER)
    runs.run_result(ctx, 1091500, time.time())
    paths = ctx.paths
    for path in (paths.settings, state.game_path(paths, 1091500), state.conf_path(paths, 1091500),
                 verify.result_path(paths, 1091500)):
        assert os.stat(path).st_mode & 0o777 == 0o600
    assert os.stat(paths.wrapper).st_mode & 0o777 == 0o755
