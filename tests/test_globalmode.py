import json
import os
import subprocess
import sys

import pytest

from decky_xess import cleanup, driver, games, globalmode, installer, report, runs, shims, state, verify
from decky_xess.package import Paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_MODULES = os.path.join(ROOT, "py_modules", "decky_xess")


class Systemd:
    """Records systemctl calls; answers vulkaninfo like a working Intel driver."""

    def __init__(self, vulkaninfo=(0, "GPU0:\n\tdeviceName = Intel(R) Graphics (PTL)\n")):
        self.calls = []
        self.vulkaninfo = vulkaninfo

    def __call__(self, cmd, timeout=0, env=None, cwd=None):
        self.calls.append((cmd, dict(env or {})))
        if cmd[0] == "vulkaninfo":
            return self.vulkaninfo
        return 0, ""


@pytest.fixture
def g(tree):
    paths = Paths(tree.home)
    pkg = tree.package(paths.pkg_root)
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2", where="usr/icd.d")
    tree.icd("radeon_icd.x86_64.json", "usr/lib64/libvulkan_radeon.so", where="usr/icd.d")
    main = tree.icd("intel_icd.x86_64.json", "home/mesa-main-c3d4571/lib64/libvulkan_intel.so",
                    "Mesa 27.0.0-devel (git-c3d4571baa)", where="home/mesa-main-c3d4571/share/vulkan/icd.d")
    return {"paths": paths, "pkg": pkg, "sysicd": sysicd, "main": main, "drm": tree.sysfs("0xb082"),
            "f": globalmode.Files(paths), "icd_dirs": (os.path.dirname(sysicd),)}


def test_session_vars(g):
    f, pkg = g["f"], g["pkg"]
    v = globalmode.session_vars(f, {"driver": {"kind": "system"}}, pkg, g["sysicd"], g["icd_dirs"])
    assert "VK_DRIVER_FILES" not in v
    assert v["VK_LOADER_LAYERS_ENABLE"] == "VK_LAYER_XESS_xmx" and v["VK_ADD_LAYER_PATH"] == pkg + "/layer"
    assert v["VKD3D_DISABLE_EXTENSIONS"] == globalmode.VKD3D_OFF and v["force_vk_vendor"] == "0"
    assert v["XESS"] == "latest"
    assert "XESS" not in globalmode.session_vars(f, {"driver": {"kind": "system"}, "xess_latest": False}, pkg,
                                                 g["sysicd"], g["icd_dirs"])
    v = globalmode.session_vars(f, {"driver": {"kind": "icd", "icd": g["main"]}}, pkg, g["sysicd"], g["icd_dirs"])
    files = v["VK_DRIVER_FILES"].split(":")
    assert files[0] == g["main"] and files[1].endswith("radeon_icd.x86_64.json") and len(files) == 2
    text = globalmode.env_file_text(v, "test")
    assert "INTC_ALT_DRIVER_EXTENSIONS_PATH='C:\\windows\\system32\\driverstore\\filerepository\\igd_faux.inf_1'" \
        in text
    with pytest.raises(ValueError):
        globalmode.env_file_text({"A": "it's"}, "x")


def test_session_driver_keeps_a_32_bit_intel_driver(g, tree):
    # 2026-12-29: with Mesa main (64-bit only) as the session driver, Steam's 32-bit side found only llvmpipe.
    f, pkg = g["f"], g["pkg"]
    sys32 = tree.icd("intel_icd.i686.json", "usr/lib/libvulkan_intel.so", "Mesa 26.3.2", where="usr/icd.d")
    tree.icd("intel_hasvk_icd.i686.json", "usr/lib/libvulkan_intel_hasvk.so", where="usr/icd.d")
    tree.icd("lvp_icd.i686.json", "usr/lib/libvulkan_lvp.so", where="usr/icd.d")
    v = globalmode.session_vars(f, {"driver": {"kind": "icd", "icd": g["main"]}}, pkg, g["sysicd"], g["icd_dirs"])
    files = v["VK_DRIVER_FILES"].split(":")
    assert files[:2] == [g["main"], sys32]
    assert g["sysicd"] not in files and not any("hasvk" in p for p in files)
    assert any(p.endswith("lvp_icd.i686.json") for p in files)
    # the session's driver is still the 64-bit Mesa main
    drv = driver.detect("", v, system_icd=g["sysicd"], package_dir=None)
    assert drv["mesa"]["version"] == "27.0.0-devel"
    # a build with its own 32-bit ICD brings it instead of the system's
    own32 = tree.icd("intel_icd.i686.json", "home/mesa-main-c3d4571/lib/libvulkan_intel.so",
                     "Mesa 27.0.0-devel (git-c3d4571baa)", where="home/mesa-main-c3d4571/share/vulkan/icd.d")
    files = globalmode.session_vars(f, {"driver": {"kind": "icd", "icd": g["main"]}}, pkg, g["sysicd"],
                                    g["icd_dirs"])["VK_DRIVER_FILES"].split(":")
    assert files[:2] == [g["main"], own32] and sys32 not in files


def test_driver_choices(g, tree):
    os.makedirs(os.path.join(g["pkg"], "lib", "mesa-stock-26.3.3"))
    with open(os.path.join(g["pkg"], "lib", "mesa-stock-26.3.3", "libvulkan_intel.so"), "wb") as fh:
        fh.write(b"\0Mesa 26.3.3\0")
    c = globalmode.driver_choices(os.path.join(tree.root, "home"), g["pkg"], g["sysicd"])
    assert [x["kind"] for x in c] == ["system", "icd", "package"]
    assert c[0]["mesa"] == "26.3.2" and c[1]["mesa"] == "27.0.0-devel" and c[1]["label"] == "mesa-main-c3d4571"
    assert c[2]["icd"] == "stock-26.3.3" and all(x["supported"] for x in c)
    cfg = {"enabled": True, "pkg": g["pkg"], "driver": {"kind": "package", "icd": "stock-26.3.3"}}
    ok, reason, v = globalmode.check(g["f"], cfg, g["sysicd"], g["drm"], Systemd())
    assert ok and "Mesa 26.3.3" in reason and v["VK_DRIVER_FILES"].startswith(os.path.join(g["f"].run, "intel_icd"))


def test_check(g, tree):
    f = g["f"]
    cfg = {"enabled": True, "pkg": g["pkg"], "driver": {"kind": "icd", "icd": g["main"]}}
    sd = Systemd()
    ok, reason, v = globalmode.check(f, cfg, g["sysicd"], g["drm"], sd)
    assert ok and "27.0.0-devel" in reason
    vk = [c for c in sd.calls if c[0][0] == "vulkaninfo"][0]
    assert vk[1]["VK_LOADER_LAYERS_ENABLE"] == "VK_LAYER_XESS_xmx" and vk[1]["VK_DRIVER_FILES"].startswith(g["main"])
    old = tree.icd("intel_icd.x86_64.json", "old/libvulkan_intel.so", "Mesa 25.3.1", where="old")
    ok, reason, _ = globalmode.check(f, dict(cfg, driver={"kind": "icd", "icd": old}), g["sysicd"], g["drm"], sd)
    assert not ok and reason.startswith("XMX not available with Mesa 25.3.1")
    ok, reason, _ = globalmode.check(f, cfg, g["sysicd"], g["drm"], Systemd((1, "ERROR_INITIALIZATION_FAILED")))
    assert not ok and "vulkaninfo failed" in reason
    ok, reason, _ = globalmode.check(f, cfg, g["sysicd"], g["drm"], Systemd((127, "not found")))
    assert ok   # no vulkaninfo: the file checks stand
    os.makedirs(f.run, exist_ok=True)
    open(f.force_fail, "w").close()
    ok, reason, _ = globalmode.check(f, cfg, g["sysicd"], g["drm"], sd)
    assert not ok and "forced" in reason


def test_run_check_falls_back(g):
    f = g["f"]
    globalmode.save_config(f, {"enabled": True, "pkg": g["pkg"], "driver": {"kind": "system", "icd": None}})
    s = globalmode.run_check(f, g["sysicd"], g["drm"], Systemd())
    assert s["ok"] is True and "VK_LAYER_XESS_xmx" in open(f.session_env).read()
    os.unlink(os.path.join(g["pkg"], "layer", "libVkLayer_xess_xmx.so"))
    s = globalmode.run_check(f, g["sysicd"], g["drm"], Systemd())
    assert s["ok"] is False and "incomplete" in s["reason"]
    text = open(f.session_env).read()
    assert "XMX OFF" in text and "=" not in text.replace("XMX OFF", "")   # no variable: Game Mode as without
    assert globalmode.read_status(f)["ok"] is False


def test_enable_disable(g, tree):
    f = g["f"]
    sd = Systemd()
    res = globalmode.enable(f, tree.steam, g["pkg"], {"kind": "system"}, PY_MODULES, sd, g["sysicd"], g["drm"])
    assert res["status"]["ok"] and res["shim"]["protons"] == 1 and res["shim"]["prefixes"] == 4
    drop = open(f.dropin).read()
    assert "ExecStartPre=-/usr/bin/python3 \"%s\" check" % f.cli in drop
    assert "EnvironmentFile=-%s" % f.session_env in drop
    assert f.dropin.endswith("systemd/user/gamescope-session-plus@.service.d/50-decky-xess.conf")
    unit = open(f.path_unit).read()
    assert "PathChanged=%s" % os.path.join(tree.proton, shims.PROTON_IGDEXT) in unit
    assert "PathModified=%s" % os.path.join(tree.sdcard, "steamapps", "compatdata") in unit
    assert os.access(f.cli, os.X_OK) and os.path.isfile(os.path.join(f.lib, "decky_xess", "globalmode.py"))
    assert os.stat(f.cli).st_mode & 0o777 == 0o755
    assert all(os.stat(p).st_mode & 0o777 == 0o600 for p in (f.config, f.dropin, f.paths.manifest))
    assert ["systemctl", "--user", "enable", "--now", "decky-xess-shim.path"] in [c[0] for c in sd.calls]
    assert shims.proton_state(tree.proton, g["pkg"])["igdext"] == "shim"
    assert all(shims.prefix_state(tree.compatdata(a))["shim"] for a in (1091500, 1182900, 264710))
    env = res["status"]["vars"]
    st = globalmode.status(f, env)
    assert st["active"] and st["config"]["enabled"] and not st["restart_needed"]
    assert globalmode.status(f, dict(env, VK_DRIVER_FILES=g["main"]))["restart_needed"]
    assert globalmode.status(f, dict(env, VK_ADD_LAYER_PATH="/old/layer"))["restart_needed"]

    out = globalmode.disable(f, tree.steam, sd)
    assert out["ok"] and ["systemctl", "--user", "stop", "decky-xess-shim.service"] in [c[0] for c in sd.calls]
    assert not os.path.exists(f.dropin) and not os.path.exists(f.path_unit)
    assert os.path.exists(f.cli)   # kept for the overlay of single games; remove_package deletes it
    assert shims.proton_state(tree.proton)["igdext"] == "stock" and not shims.prefix_state(tree.compatdata(1091500))["shim"]
    assert installer.Manifest(f.paths.manifest).scoped("global") == []
    assert "global XMX mode off" in open(f.session_env).read() and out["restart_needed"]
    assert globalmode.status(f, {"VK_LOADER_LAYERS_ENABLE": "VK_LAYER_XESS_xmx"})["restart_needed"]


def test_enable_refuses_unsupported(g, tree):
    old = tree.icd("intel_icd.x86_64.json", "old/libvulkan_intel.so", "Mesa 25.3.1", where="old")
    with pytest.raises(installer.SetupError, match="would not work"):
        globalmode.enable(g["f"], tree.steam, g["pkg"], {"kind": "icd", "icd": old}, PY_MODULES, Systemd(),
                          g["sysicd"], g["drm"])
    assert not os.path.exists(g["f"].dropin) and installer.Manifest(g["paths"].manifest).actions == []


def test_reshim_waits_for_a_new_prefix(g, tree):
    f = g["f"]
    globalmode.save_config(f, {"enabled": True, "pkg": g["pkg"], "driver": {"kind": "system", "icd": None}})
    new = tree.compatdata(777)
    os.makedirs(os.path.join(new, "pfx"))
    sleeps = []

    def sleep(t):   # Proton makes the prefix's driver store while the watcher waits
        sleeps.append(t)
        os.makedirs(os.path.join(shims.system32(new), "driverstore", "filerepository"))
    res = globalmode.reshim(f, tree.steam, wait=60, sleep=sleep)
    assert sleeps == [5] and res["waiting"] == [] and shims.prefix_state(new)["shim"]


def test_reshim_rechecks_after_sleep(g, tree):
    f = g["f"]
    globalmode.save_config(f, {"enabled": True, "pkg": g["pkg"]})
    os.makedirs(os.path.join(tree.compatdata(777), "pfx"))

    def sleep(_):
        globalmode.disable(f, tree.steam, Systemd())

    assert globalmode.reshim(f, tree.steam, 60, sleep)["skipped"] == "global mode off"
    assert not installer.Manifest(f.paths.manifest).actions


def test_stale_environment_removed_before_check(g, monkeypatch):
    f = g["f"]
    globalmode.save_config(f, {"enabled": True, "pkg": g["pkg"]})
    globalmode.run_check(f, g["sysicd"], g["drm"], Systemd())
    assert globalmode.LAYER in open(f.session_env).read()

    def crash(*args):
        raise SystemExit()

    monkeypatch.setattr(globalmode, "check", crash)
    with pytest.raises(SystemExit):
        globalmode.run_check(f)
    assert not os.path.exists(f.session_env)


def test_step_errors_and_restart(g, tree):
    first = [True]

    def fail(cmd, **kw):
        if cmd[0] == "vulkaninfo" and first:
            first.pop()
            return 0, ""
        # systemctl must not wait under the writer lock.
        if cmd[0] == "systemctl":
            import fcntl
            with open(os.path.join(g["paths"].base, ".lock")) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return 1, "broken"

    ctx = report.Context(tree.home, sys_drm=g["drm"], system_icd=g["sysicd"])
    res = games.global_enable(ctx, {}, fail)
    assert not res["ok"] and "enable --now" in res["error"] and "vulkaninfo failed" in res["error"]
    assert len(res["steps"]) == 3 and not any(s["ok"] for s in res["steps"])
    assert "broken" in games.restart_game_mode(ctx, fail)["error"]
    off = games.global_disable(ctx, fail)
    assert not off["ok"] and "stop decky-xess-shim.service" in off["error"] and off["steps"][-1]["ok"]


def test_cli_fails_safe(g, tree):
    f = g["f"]
    globalmode.save_config(f, {"enabled": True, "pkg": g["pkg"], "driver": {"kind": "system", "icd": None}})
    globalmode.install_units(f, tree.steam, PY_MODULES)
    env = {"HOME": tree.home, "PATH": "/usr/bin:/bin"}
    p = subprocess.run([sys.executable, f.cli, "check"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert p.returncode == 0 and b"decky-xess: XMX" in p.stderr
    st = json.loads(subprocess.run([sys.executable, f.cli, "status"], env=env, stdout=subprocess.PIPE).stdout)
    assert st["enabled"] is True and "ok" in st


def test_games_inject_flow(g, tree, tmp_path):
    from test_optiscaler import make_tools, plague
    paths = g["paths"]
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=g["drm"], system_icd=g["sysicd"],
                         proc=os.path.join(tree.root, "noproc"))
    state.save_plugin_settings(paths, {"read_only": False})
    specs, fetch, runner = make_tools(tmp_path)
    games.setup_tools(ctx, fetch=fetch, runner=runner, specs=specs)
    plague(tree)
    wrapper = os.path.join(ROOT, "bin", "decky-xess-run")
    opts = ("VK_DRIVER_FILES=%s intel_storage_cache_policy_wt=false VKD3D_SHADER_QUIRKS=Z:/q.txt %%command%% "
            "-FastLaunch" % g["main"])
    with pytest.raises(games.WriteRefused, match="XMX is not on"):
        games.enable_inject(ctx, 1182900, opts, {}, wrapper)
    games.global_enable(ctx, {"kind": "system"}, runner=Systemd())
    res = games.enable_inject(ctx, 1182900, opts, {}, wrapper)
    # the wrapper only: no XMX_STOCK_ICD (the session's layer serves the game), the game's options kept
    assert res["options"] == opts.replace("%command%", paths.wrapper + " %command%")
    games.confirm(ctx, 1182900, res["options"])
    conf = state.read_conf(state.conf_path(paths, 1182900))
    assert conf["INJECT"] == "1" and conf["REQUIRE_XMX"] == "1" and conf["INJECT_DIR"].endswith("x64")
    r = report.game_report(ctx, 1182900, res["options"])
    assert r["injection"]["dir"] and r["settings"]["optipatcher"] is True
    chk = runs.launch_check(ctx, 1182900, res["options"])
    assert chk["expects"] and chk["refused"] and chk["problems"] == ["XMX is not active yet."]
    rr = runs.run_result(ctx, 1182900, 1.0)
    assert rr["expects"] and rr["status"] == "no_canary"
    with open(os.path.join(conf["INJECT_DIR"], "OptiScaler.log"), "w") as fh:
        fh.write("[I] Upscalers.Dx12Upscaler: xess\n")
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "not_used"  # FSR is also available
    os.unlink(os.path.join(conf["INJECT_DIR"], "ffx_fsr2_api_x64.dll"))
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "dlss_hidden"
    os.unlink(os.path.join(conf["INJECT_DIR"], "nvngx_dlss.dll"))
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "not_used"
    with open(os.path.join(conf["INJECT_DIR"], "APlagueTaleRequiem_x64.exe"), "ab") as exe:
        exe.write(b"NVSDK_NGX")
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "dlss_hidden"
    with open(os.path.join(conf["INJECT_DIR"], "OptiScaler.log"), "a") as fh:
        fh.write("[I] NVSDK_NGX_D3D12_Init_Ext AppId: 1\n")
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "not_used"
    assert report.game_report(ctx, 1182900, res["options"])["last_run"]["status"] == "not_used"
    with open(os.path.join(conf["INJECT_DIR"], "OptiScaler.log"), "a") as fh:
        fh.write("[I] NVSDK_NGX_D3D12_CreateFeature Creating new xess upscaler\n")
    assert runs.run_result(ctx, 1182900, 1.0)["status"] == "no_canary"   # XeSS ran, no XMX: a failure
    kdir = os.path.join(r["compatdata"], "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir, exist_ok=True)
    open(os.path.join(kdir, "anv_canary"), "w").close()
    rr = runs.run_result(ctx, 1182900, 1.0)
    assert rr["status"] == "xmx" and rr["used"] and rr["text"].startswith("XeSS ran on XMX")
    assert report.game_report(ctx, 1182900, res["options"])["last_run"]["text"] == rr["text"]
    with pytest.raises(games.WriteRefused, match="switch the plugin off"):
        games.remove_package(ctx)
    off = games.disable_inject(ctx, 1182900, res["options"])
    assert off["options"] == opts
    games.confirm(ctx, 1182900, opts)
    assert not os.path.exists(os.path.join(tree.common, "APlagueTaleRequiem", "x64", "dxgi.dll"))
    with pytest.raises(games.WriteRefused, match="every game\" off"):
        games.remove_package(ctx)
    games.global_disable(ctx, runner=Systemd())
    assert games.remove_package(ctx)["log"]


def test_last_run_since(tree):
    paths = Paths(tree.home)
    cd = tree.compatdata(1091500)
    r = verify.last_run(1091500, cd, paths, since=1000.0)
    assert r["status"] == "no_canary" and r["start"] == 1000.0


def test_proton_experimental_switch_and_undo(g, tree, tmp_path):
    from decky_xess import shims, steam
    from test_optiscaler import make_tools, plague
    # a Proton 11.0 whose DXVK hides the Intel GPU, the game's last run on it
    p11 = os.path.join(tree.common, "Proton 11.0")
    d = os.path.join(p11, os.path.dirname(shims.DXVK_DXGI))
    os.makedirs(d)
    with open(os.path.join(d, "dxgi.dll"), "wb") as f:
        f.write(b"MZ Detected XeSS usage, hiding Intel GPU Vendor")
    open(os.path.join(p11, "proton"), "w").close()
    with open(os.path.join(tree.compatdata(1182900), "config_info"), "w") as f:
        f.write("11.0-100\n%s/files/share/fonts/\n" % p11)
    ctools = os.path.join(tree.steam, "compatibilitytools.d", "GE-Proton10-1")
    os.makedirs(ctools)
    with open(os.path.join(ctools, "compatibilitytool.vdf"), "w") as f:
        f.write('"compatibilitytools" { "compat_tools" { "GE-Proton10-1" { "install_path" "." "display_name" "GE for games" } } }')
    assert steam.tool_dir(tree.steam, "proton_experimental") == tree.proton
    assert steam.tool_dir(tree.steam, "proton_11") == p11
    assert steam.tool_dir(tree.steam, "GE-Proton10-1") == ctools
    assert steam.tool_dir(tree.steam, "proton_99") is None and steam.tool_dir(tree.steam, "") is None
    assert steam.tool_display_name(tree.steam, "proton_11") == "Proton 11.0"
    assert steam.tool_display_name(tree.steam, "GE-Proton10-1") == "GE for games"
    assert steam.tool_display_name(tree.steam, "") == "Steam's default"

    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=g["drm"], system_icd=g["sysicd"],
                         proc=os.path.join(tree.root, "noproc"))
    specs, fetch, runner = make_tools(tmp_path)
    games.setup_tools(ctx, fetch=fetch, runner=runner, specs=specs)
    games.global_enable(ctx, {"kind": "system"}, runner=Systemd())
    globalmode.run_check(globalmode.Files(g["paths"]), g["sysicd"], g["drm"], Systemd())
    plague(tree)
    wrapper = os.path.join(ROOT, "bin", "decky-xess-run")
    assert report.game_report(ctx, 1182900, "")["proton_hides_intel"] is True
    with pytest.raises(games.WriteRefused, match="Proton Experimental"):
        games.enable_inject(ctx, 1182900, "", {}, wrapper)
    # the frontend remembers Proton 11.0, sets Proton Experimental, and passes the tool it reads back
    games.remember_compat(ctx, 1182900, "proton_11", "proton_experimental")
    rep = report.game_report(ctx, 1182900, "", False, "proton_experimental")
    assert rep["compat"]["previous_name"] == "Proton 11.0" and rep["compat"]["previous"] == "proton_11"
    assert rep["proton_hides_intel"] is False and rep["proton"]["selected"]["name"] == "Proton - Experimental"
    res = games.enable_inject(ctx, 1182900, "", {"compat_tool": "proton_experimental"}, wrapper)
    games.confirm(ctx, 1182900, res["options"])
    off = games.disable_inject(ctx, 1182900, res["options"], current_tool="proton_experimental")
    assert off["compat_restore"] == "proton_11" and off["options"] == ""
    games.forget_compat(ctx, 1182900)
    assert state.load_game(g["paths"], 1182900).get("compat") is None


def test_uninstalled_game_cleanup(g, tree, tmp_path):
    from test_optiscaler import make_tools, plague
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=g["drm"], system_icd=g["sysicd"],
                         proc=os.path.join(tree.root, "noproc"))
    specs, fetch, runner = make_tools(tmp_path)
    games.setup_tools(ctx, fetch=fetch, runner=runner, specs=specs)
    games.global_enable(ctx, {"kind": "system"}, runner=Systemd())
    globalmode.run_check(globalmode.Files(g["paths"]), g["sysicd"], g["drm"], Systemd())
    plague(tree)
    wrapper = os.path.join(ROOT, "bin", "decky-xess-run")
    res = games.enable_inject(ctx, 1182900, "", {}, wrapper)
    games.confirm(ctx, 1182900, res["options"])
    games.set_overlay(ctx, 1182900, res["options"], True, wrapper)
    assert cleanup.uninstalled_games(ctx) == []
    with pytest.raises(games.WriteRefused, match="installed"):
        cleanup.forget_uninstalled(ctx, 1182900)
    # Steam uninstalls the game: the manifest goes, the folder stays with the plugin's files and the game's cache
    os.unlink(os.path.join(tree.steam, "steamapps", "appmanifest_1182900.acf"))
    folder = os.path.join(tree.common, "APlagueTaleRequiem")
    with open(os.path.join(folder, "vkd3d-proton.cache"), "w") as f:
        f.write("cache")
    left = cleanup.uninstalled_games(ctx)
    assert [x["appid"] for x in left] == [1182900] and left[0]["folder"] == os.path.realpath(folder)
    assert "folder_size" not in left[0] and any(p.endswith("dxgi.dll") for p in left[0]["plugin_files"])
    assert cleanup.leftover_size(ctx, 1182900)["folder_size"] > 0
    os.makedirs(g["paths"].cache, exist_ok=True)
    with open(verify.hook_log_path(g["paths"], 1182900), "w") as f:
        f.write("XESS=latest: libxess.dll 1.1.0.21 -> 2.0.2.68\n")
    edits = cleanup.forget_uninstalled(ctx, 1182900, False, res["options"], "proton_11")
    assert not edits["done"] and edits["options_reset"] == "" and edits["compat_reset"] is None
    assert os.path.exists(state.game_path(g["paths"], 1182900))
    out = cleanup.forget_uninstalled(ctx, 1182900, False, "", "proton_11")
    assert not os.path.exists(verify.hook_log_path(g["paths"], 1182900))
    assert os.path.isfile(os.path.join(folder, "vkd3d-proton.cache"))
    assert not os.path.exists(os.path.join(folder, "x64", "dxgi.dll"))
    assert out["done"] and out["options_reset"] == "" and out["compat_reset"] is None
    for p in (state.game_path(g["paths"], 1182900), state.conf_path(g["paths"], 1182900),
              os.path.join(g["paths"].base, "run", "overlay-1182900.conf")):
        assert not os.path.exists(p)
    assert installer.Manifest(g["paths"].manifest).scoped("inject:1182900") == []
    assert not [a for a in installer.Manifest(g["paths"].manifest).actions if "/compatdata/1182900/" in a["path"]]
    assert any("/compatdata/1091500/" in a["path"] for a in installer.Manifest(g["paths"].manifest).actions)
    assert cleanup.uninstalled_games(ctx) == []
    # with the whole folder: a fresh record of the same game, then the folder goes too
    state.save_game(g["paths"], dict(state.load_game(g["paths"], 1182900),
                                     settings=dict(state.DEFAULT_SETTINGS, inject_dir=os.path.join(folder, "x64"))))
    cleanup.forget_uninstalled(ctx, 1182900, remove_folder=True)
    assert not os.path.exists(folder) and os.path.isdir(tree.common)


def test_frame_generation_in_the_global_mode(g, tree):
    """Silent Hill 2 (2026-12-21): FSR 3.1.1 in one amd_fidelityfx_dx12.dll, no XeSS-FG of its own; FSR=xess
    XESS_FG=<n> runs its FSR frame generation on XeSS-FG; the wrapper puts both in without XMX or injection."""
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=g["drm"], system_icd=g["sysicd"],
                         proc=os.path.join(tree.root, "noproc"))
    wrapper = os.path.join(ROOT, "bin", "decky-xess-run")
    calls = []

    def runner(cmd, timeout=None):
        calls.append(cmd)
        d = os.path.join(cmd[2], "ffx")
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "amd_fidelityfx_loader_dx12.dll"), "w").close()
        return 0, "ok"

    os.makedirs(os.path.join(g["pkg"], "tools"), exist_ok=True)
    open(os.path.join(g["pkg"], "tools", "get-ffx.sh"), "w").close()
    with pytest.raises(games.WriteRefused):              # no global mode, no XMX for the game: no XMX at all
        games.set_frame_generation(ctx, 1091500, "", 2, os.path.join(ROOT, "bin", "decky-xess-run"), runner=runner)
    games.global_enable(ctx, {"kind": "system"}, runner=Systemd())
    globalmode.run_check(globalmode.Files(g["paths"]), g["sysicd"], g["drm"], Systemd())
    rep = report.game_report(ctx, 1091500, "")          # the fixture's Cyberpunk: amd_fidelityfx_dx12.dll
    assert rep["fg"]["route"] == "fsr" and rep["fg"]["single"]
    opts = "VK_DRIVER_FILES=/x.json %command% --launcher-skip"
    res = games.set_frame_generation(ctx, 1091500, opts, 3, wrapper, runner=runner)
    assert res["changed"] and g["paths"].wrapper + " %command%" in res["options"] and res["notes"]
    assert calls and calls[0][1].endswith("tools/get-ffx.sh")
    games.confirm(ctx, 1091500, res["options"])
    conf = state.read_conf(state.conf_path(g["paths"], 1091500))
    assert conf["XESS_FG"] == "3" and conf["FSR"] == "xess" and conf["XMX"] == "0" and conf["INJECT"] == "0"
    res2 = games.set_frame_generation(ctx, 1091500, res["options"], 2, wrapper, runner=runner)
    assert not res2["changed"] and len(calls) == 1      # the loader is there: not fetched again
    off = games.set_frame_generation(ctx, 1091500, res["options"], 0, wrapper, runner=runner)
    assert off["options"] == opts
    games.confirm(ctx, 1091500, opts)
    assert state.read_conf(state.conf_path(g["paths"], 1091500)).get("FSR", "") == ""
    # FSR 2 only (A Plague Tale): no frame generation XeSS-FG can take over
    assert report.game_report(ctx, 1182900, "")["fg"]["route"] is None
    with pytest.raises(games.WriteRefused, match="No frame generation"):
        games.set_frame_generation(ctx, 1182900, "", 2, wrapper, runner=runner)
