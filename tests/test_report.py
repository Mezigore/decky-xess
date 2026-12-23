import json
import os
import time

from decky_xess import package, report, session, state, verify


def ctx_for(tree, sysicd, proc=None, journal=None):
    proc = proc or os.path.join(tree.root, "proc")
    os.makedirs(proc, exist_ok=True)
    return report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0xb082"), system_icd=sysicd,
                          proc=proc, journal=journal)


def main_icd(tree):
    return tree.icd("intel_icd.x86_64.json", "mesa-main/lib64/libvulkan_intel.so",
                    "Mesa 27.0.0-devel (git-c3d4571baa)", where="mesa-main/icd.d")


def test_cyberpunk_with_the_hand_made_route(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    main = main_icd(tree)
    pkg = tree.package(tree.home)
    opts = ("VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s XESS=latest %s/xmx-stock.sh %%command%% --launcher-skip"
            % (main, main, pkg))
    r = report.game_report(ctx_for(tree, sysicd), 1091500, opts)
    assert r["found"] and r["name"] == "Cyberpunk 2077"
    assert r["driver"]["source"] == "launch options (VK_DRIVER_FILES)"
    assert r["driver"]["mesa"]["version"] == "27.0.0-devel"
    assert r["gpu"] == {"card": "card1", "device": "0xb082", "generation": "xe3"}
    assert r["support"]["ok"] is True
    assert r["route"] == "manual" and r["manual_script"].endswith("/xmx-stock.sh")
    assert r["package"]["dir"] == pkg and not r["package"]["managed"] and r["package"]["source"] == "launch options"
    assert r["xess_latest"] == {"allowed": True, "reason": "XeSS 2.0.2.68 can replace version 2.0.1.41.",
                                "version": "2.0.1.41"}
    assert r["proton"]["name"] == "Proton - Experimental" and r["proton"]["configured"] == "proton_experimental"
    assert r["proton_files"]["igdext"] == "stock" and r["proton_files"]["hook"] == "none"
    assert r["prefix_files"]["ready"] and not r["prefix_files"]["shim"]
    assert r["last_run"]["status"] == "never"
    assert r["settings"] == state.DEFAULT_SETTINGS
    json.dumps(r)   # what the frontend gets must be plain data


def test_system_driver_without_package(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    r = report.game_report(ctx_for(tree, sysicd), 1182900, "")
    assert r["driver"]["source"] == "system"
    assert r["support"]["ok"] is None and "not installed" in r["support"]["reason"]
    assert r["package"]["present"] is False
    assert r["xess_latest"]["allowed"] is False and r["xess_latest"]["reason"] == "No replaceable XeSS version found."
    assert r["proton"]["configured"] == "proton_10"


def test_anticheat_blocks_newer_xess(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    r = report.game_report(ctx_for(tree, sysicd), 9000001, "%command%")
    assert [a["name"] for a in r["files"]["anticheat"]] == ["EasyAntiCheat"]
    assert r["xess_latest"]["allowed"] is False and "anti-cheat" in r["xess_latest"]["reason"]


def test_newer_xess_current_and_unknown_versions():
    for version, reason in (("2.0.2.68", "Already the newest XeSS (2.0.2.68)."),
                            (None, "Couldn't identify the game's XeSS version.")):
        files = {"anticheat": [], "dlls": [{"name": "libxess.dll", "version": version}]}
        assert report.xess_latest_check(files) == {"allowed": False, "reason": reason, "version": version}


def test_session_driver_from_steam_process(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    sess_icd = tree.icd("intel_icd.x86_64.json", "sess/libvulkan_intel.so", "Mesa 26.1.2", where="sess")
    proc = os.path.join(tree.root, "proc")
    for pid, comm, env in (("17", "bash", b"VK_DRIVER_FILES=/wrong.json\0"),
                           ("42", "steam", b"HOME=/h\0VK_DRIVER_FILES=" + sess_icd.encode() + b"\0X=1\0")):
        os.makedirs(os.path.join(proc, pid))
        with open(os.path.join(proc, pid, "comm"), "w") as f:
            f.write(comm + "\n")
        with open(os.path.join(proc, pid, "environ"), "wb") as f:
            f.write(env)
    r = report.game_report(ctx_for(tree, sysicd, proc=proc), 1091500, "%command%")
    assert r["driver"]["source"] == "session (VK_DRIVER_FILES)"
    assert r["driver"]["session_source"] == "Steam's environment"
    assert r["driver"]["mesa"]["version"] == "26.1.2"


def test_environment_d(tree):
    d = os.path.join(tree.home, ".config", "environment.d")
    os.makedirs(d)
    with open(os.path.join(d, "50-xess-xmx.conf"), "w") as f:
        f.write('# c\nVK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx"\nMESA=perf-26.3.2\nOTHER=1\n')
    env, src = session.session_env(tree.home, proc=os.path.join(tree.root, "noproc"))
    assert src == "environment.d"
    assert env == {"VK_LOADER_LAYERS_ENABLE": "VK_LAYER_XESS_xmx", "MESA": "perf-26.3.2"}


def test_unknown_game_and_list(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    ctx = ctx_for(tree, sysicd)
    assert report.game_report(ctx, 12345, "")["found"] is False
    games = report.list_games(ctx)
    assert [g["appid"] for g in games] == [1182900, 1091500, 9000001, 264710]
    assert games[1]["proton"] == "Proton - Experimental"


def test_managed_package_wins(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    ctx = ctx_for(tree, sysicd)
    tree.package(tree.home)
    own = tree.package(ctx.paths.pkg_root)
    r = report.game_report(ctx, 1091500, "")
    assert r["package"]["dir"] == own and r["package"]["managed"] is True
    assert r["support"]["ok"] is True


def write_run(paths, appid, start, result="layer"):
    os.makedirs(paths.runs, exist_ok=True)
    with open(verify.run_path(paths, appid), "w") as f:
        f.write("START=%d\nRESULT=%s\n" % (start, result))


def test_last_run_states(tree):
    paths = package.Paths(tree.home)
    cd = tree.compatdata(1091500)
    kdir = os.path.join(cd, "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir)
    canary = os.path.join(kdir, "anv_canary")
    with open(canary, "w") as f:
        f.write("x")
    now = time.time()
    os.utime(canary, (now - 3600, now - 3600))
    assert verify.last_run(1091500, cd, paths)["status"] == "xmx_other"
    write_run(paths, 1091500, now - 60)
    seen = []
    r = verify.last_run(1091500, cd, paths, journal=lambda t: seen.append(t) or ["xess-xmx: xmx-stock: driver x"])
    assert r["status"] == "no_canary" and seen == [int(now - 60)] and r["journal"]
    os.utime(canary, (now, now))
    assert verify.last_run(1091500, cd, paths)["status"] == "xmx"
    with open(os.path.join(kdir, "compile_failed.txt"), "w") as f:
        f.write("k1\n")
    assert verify.last_run(1091500, cd, paths)["status"] == "compile_failed"
    write_run(paths, 1091500, now, "unchanged: package missing")
    r = verify.last_run(1091500, cd, paths)
    assert r["status"] == "unchanged" and r["text"] == "started unchanged: package missing"


def test_hook_log(tree):
    paths = package.Paths(tree.home)
    os.makedirs(paths.cache)
    with open(os.path.join(paths.cache, "hook-1091500.log"), "w") as f:
        f.write("start: XESS=latest\nswapped libxess.dll\n\n")
    r = verify.last_run(1091500, None, paths)
    assert r["hook_last"] == "swapped libxess.dll" and r["status"] == "never"


def test_only_a_wrapper_from_this_launch_counts(tree):
    paths = package.Paths(tree.home)
    cd = tree.compatdata(1091500)
    kdir = os.path.join(cd, "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir)
    canary = os.path.join(kdir, "anv_canary")
    open(canary, "w").close()
    os.utime(canary, (1002, 1002))
    write_run(paths, 1091500, 1000)
    assert verify.last_run(1091500, cd, paths, since=1005)["status"] == "xmx"
    for since in (1005.1, 1040):
        r = verify.last_run(1091500, cd, paths, since=since)
        assert r["status"] == "no_canary" and r["start"] == since and r["result"] is None
    for name in ("compile_failed.txt", "compile_failed_heap.txt"):
        failed = os.path.join(kdir, name)
        open(failed, "w").close()
        os.utime(failed, (999, 999))
    r = verify.last_run(1091500, cd, paths, since=1000)
    assert r["status"] == "xmx" and r["compile_failed"] == []
    os.utime(failed, (1000, 1000))
    assert verify.last_run(1091500, cd, paths, since=1000)["status"] == "compile_failed"


def test_summary_names_a_proton_that_hides_intel(tree):
    from decky_xess import shims
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    d = os.path.join(tree.proton, os.path.dirname(shims.DXVK_DXGI))
    os.makedirs(d)
    with open(os.path.join(d, "dxgi.dll"), "wb") as f:
        f.write(b"MZ Detected XeSS usage, hiding Intel GPU Vendor")
    ctx = ctx_for(tree, sysicd)
    pkg = tree.package(ctx.paths.pkg_root)
    report.globalmode.save_config(report.globalmode.Files(ctx.paths), {"enabled": True, "pkg": pkg,
                                                                      "driver": {"kind": "system"}})
    rep = report.game_report(ctx, 1182900, "")   # DLSS only
    assert rep["proton_hides_intel"] is True
    assert rep["summary"]["text"] in (report.PROTON_HIDES, "Restart Game Mode to switch XMX on")


def test_dx12_hint_only_for_games_with_a_switch(tree, monkeypatch):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    ctx = ctx_for(tree, sysicd)
    x64 = os.path.join(tree.common, "Cyberpunk 2077", "bin", "x64")
    exe = os.path.join(x64, "Cyberpunk2077.exe")
    with open(exe, "wb") as f:      # imports both, as Shadow of the Tomb Raider's SOTTR.exe
        f.write(b"MZ" + b"\0" * 64 + b"D3D11CreateDevice\0D3D12CreateDevice\0")
    game = report.steam.find_game(ctx.steam_root, 1091500)
    monkeypatch.setattr(report.steam, "find_game", lambda *_: game)
    assert report.game_report(ctx, 750920, "")["xess_needs_dx12"] is True  # Shadow of the Tomb Raider
    assert report.game_report(ctx, 2124490, "")["xess_needs_dx12"] is False  # Silent Hill 2
    with open(os.path.join(x64, "libxess_dx11.dll"), "wb") as f:
        f.write(b"MZ")
    assert report.game_report(ctx, 750920, "")["xess_needs_dx12"] is False


def test_auxiliary_libraries_are_not_upscalers(tree):
    ctx = ctx_for(tree, main_icd(tree))
    folder = os.path.join(tree.common, "APlagueTaleRequiem", "x64")
    for name in os.listdir(folder):
        os.unlink(os.path.join(folder, name))
    for name in ("nvngx_dlssg.dll", "nvngx_dlssd.dll", "libxell.dll", "libxess_fg.dll",
                 "amd_fidelityfx_framegeneration_dx12.dll", "amd_fidelityfx_loader_dx12.dll"):
        open(os.path.join(folder, name), "w").close()
    exe = os.path.join(folder, "game.exe")
    with open(exe, "wb") as f:
        f.write(b"NVSDK_NGX_D3D12_Init")
    r = report.game_report(ctx, 1182900, "")
    assert not r["has_dlss_fsr"] and not r["has_xess"] and r["dlss_evidence"]
    with open(exe, "ab") as f:
        f.write(b"ffxFsr2ContextCreate")
    assert report.game_report(ctx, 1182900, "")["has_dlss_fsr"]


def test_summary_wording_and_hint():
    rep = {"global": {"config": {"enabled": True}, "check": {"ok": True}, "active": True}, "settings": {},
           "proton_files": {"igdext": "shim"},
           "support": {"ok": True}, "last_run": {"status": "never"}, "has_xess": True, "has_dlss_fsr": False,
           "files": {"anticheat": []}, "xess_needs_dx12": True}
    for status in ("never", "xmx_other"):
        rep["last_run"] = {"status": status}
        s = report.summary(rep)
        assert s["state"] == "unverified" and "start the game once" in s["text"] and s["hint"] == report.DX12_HINT
    rep["last_run"] = {"status": "xmx"}
    s = report.summary(rep)
    assert s["state"] == "active" and s["text"] == "XMX was available to XeSS in the last run."
    rep.update(settings={"inject": True}, route="plugin")      # OptiScaler brings its own XeSS
    rep["last_run"]["used"] = True
    assert report.summary(rep)["text"] == "XeSS ran on Intel's XMX units in the last run."
    rep["last_run"] = {"status": "xmx", "start": 123}
    rep["injection"] = {"log": {"upscaler": True, "mtime": 122}}
    assert "available" in report.summary(rep)["text"]
    rep["injection"]["log"]["mtime"] = 124
    assert "XeSS ran" in report.summary(rep)["text"]
    assert "hint" not in report.summary(rep)
    rep["settings"], rep["xess_needs_dx12"] = {}, False
    assert "hint" not in report.summary(rep)


def test_unverified_even_after_a_successful_run():
    rep = {"global": {"config": {"enabled": True}, "active": True}, "settings": {}, "support": {"ok": True},
           "proton_files": {"igdext": "shim"}, "last_run": {"status": "xmx"}, "has_xess": True}
    assert report.summary(dict(rep, support={"ok": None, "reason": "unknown"}))["state"] == "unverified"
    for key in ("xmx", "inject", "fg", "overlay", "fsr_xess"):
        s = report.summary(dict(rep, route="none", settings={key: 1}))
        assert s == {"state": "unverified", "text": "Plugin files missing from this game's launch options."}
    for igdext in ("stock", "none"):
        s = report.summary(dict(rep, proton_files={"igdext": igdext, "name": "Proton 11"}))
        assert s["state"] == "unverified" and "Proton 11" in s["text"]


def test_player_summary_keeps_technical_last_run_text_in_details():
    rep = {"global": {"config": {"enabled": True}, "active": True}, "settings": {}, "support": {"ok": True},
           "proton_files": {"igdext": "shim"}, "has_xess": True}
    for status in ("no_canary", "compile_failed", "refused", "unchanged", "dlss_hidden", "not_used"):
        s = report.summary(dict(rep, last_run={"status": status, "text": "raw diagnostics"}))
        assert "raw diagnostics" not in s["text"]
        if status == "compile_failed":
            assert s == {"state": "failed", "text": "XeSS ran without XMX (slower) in the last run."}


def test_launch_block_only_for_an_enforced_launch(tree):
    ctx = ctx_for(tree, main_icd(tree))
    id = 1182900
    opts = ctx.paths.wrapper + " %command%"
    s = dict(state.DEFAULT_SETTINGS, inject=True)
    state.save_game(ctx.paths, {"appid": id, "settings": s})
    def summary(options=opts):
        return report.game_report(ctx, id, options)["summary"]["text"]
    state.write_conf(ctx.paths, id, s, ctx.paths.pkg_dir())
    assert summary() == "Won't start: XMX is off. Switch on XMX for every game."
    assert not summary("").startswith("Won't start")
    state.write_conf(ctx.paths, id, s, ctx.paths.pkg_dir(), require_xmx=False)
    assert not summary().startswith("Won't start")
    state.write_conf(ctx.paths, id, dict(s, inject=False, overlay=True), ctx.paths.pkg_dir())
    assert not summary().startswith("Won't start")


def test_fsr_inside_the_executable_counts_as_fsr(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    ctx = ctx_for(tree, sysicd)
    x64 = os.path.join(tree.common, "APlagueTaleRequiem", "x64")
    for f in os.listdir(x64):                       # no FSR or DLSS library left
        os.unlink(os.path.join(x64, f))
    r = report.game_report(ctx, 1182900, "")
    assert not r["has_dlss_fsr"] and not [d for d in r["files"]["dlls"] if d.get("in_exe")]
    with open(os.path.join(x64, "APlagueTaleRequiem_x64.exe"), "wb") as f:
        f.write(b"MZ D3D12CreateDevice\0ffxFsr2ContextCreate\0")
    r = report.game_report(ctx, 1182900, "")
    exe = [d for d in r["files"]["dlls"] if d.get("in_exe")]
    assert r["has_dlss_fsr"] and len(exe) == 1 and exe[0]["family"] == "fsr"
    assert exe[0]["name"] == "FSR 2 in APlagueTaleRequiem_x64.exe" and exe[0]["version"] is None
    json.dumps(r)


def test_fsr_in_the_exe_only_without_an_fsr_library(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    ctx = ctx_for(tree, sysicd)
    with open(os.path.join(tree.common, "Cyberpunk 2077", "bin", "x64", "Cyberpunk2077.exe"), "wb") as f:
        f.write(b"MZ D3D12CreateDevice\0ffxFsr3UpscalerContextCreate\0")   # Silent Hill 2's exe has it too
    r = report.game_report(ctx, 1091500, "")
    assert not [d for d in r["files"]["dlls"] if d.get("in_exe")]
    assert r["fg"] == {"route": "fsr", "single": True, "text": r["fg"]["text"]}


def test_one_walk_and_short_panel_cache(tree, monkeypatch):
    from pathlib import Path
    ctx = ctx_for(tree, main_icd(tree))
    root = Path(tree.common) / "Cyberpunk 2077"
    (root / "big.exe").write_bytes(b"big game")
    (root / "small-Win64-Shipping.exe").touch()
    (root / "linked.exe").symlink_to(root / "big.exe")
    deep = root / "a/b/c/d/e/f"
    (deep / "g").mkdir(parents=True)
    (deep / "depth6.exe").touch()
    (deep / "g/depth7.exe").touch()
    visits = []
    scandir = os.scandir

    def count(path):
        if path == str(root):
            visits.append(path)
        return scandir(path)

    monkeypatch.setattr(os, "scandir", count)
    now = [100]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    def panel(options="", **kw):
        return report.game_report(ctx, 1091500, options, **kw)
    first = panel()
    assert [c["exe"] for c in first["injection"]["candidates"]] == ["small-Win64-Shipping.exe", "big.exe", "depth6.exe"]
    assert panel() == first and len(visits) == 1
    now[0] += 5
    panel()
    assert len(visits) == 2
    assert panel(choice={"exe_dir": "", "exe": "big.exe"})["injection"]["selected"]["exe"] == "big.exe"
    assert panel("-keep")["launch_options"] == "-keep"
    assert panel(running=True)["running"]
    assert panel(compat_tool="proton_99")["proton_files"] is None
    panel()
    assert len(visits) == 7
    write_run(ctx.paths, 1091500, 1000, "refused: missing")
    assert panel()["last_run"]["status"] == "refused"
    status = Path(report.globalmode.Files(ctx.paths).status)
    status.parent.mkdir(parents=True, exist_ok=True)
    status.write_text(json.dumps({"ok": False, "reason": "test"}))
    assert panel()["global"]["check"]["reason"] == "test"
    os.utime(root, (1000, 1000))
    panel()
    assert len(visits) == 10
