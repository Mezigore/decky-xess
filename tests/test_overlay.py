import os
import time

from decky_xess import games, overlay, report, state
from decky_xess.package import Paths
from test_installer import WRAPPER

LOG = """[17:54:16.281319] [I] Upscalers.Dx12Upscaler: xess
[17:54:25.946873] [I] NVSDK_NGX_D3D12_CreateFeature Creating new xess upscaler
[17:54:25.946930] [I] IFeature::SetInitParameters Render Resolution: 1280x800, Display Resolution 1920x1200, Quality: 2
[17:54:25.974684] [I] XeSSProxy::Version XeSS Version: v2.0.2
"""
DLSS = [{"family": "dlss", "name": "nvngx_dlss.dll"}]


def test_parse_optiscaler_log():
    assert overlay.parse_optiscaler(LOG) == {"render": (1280, 800), "display": (1920, 1200), "quality": "Quality",
                                             "version": "2.0.2"}
    assert overlay.parse_optiscaler("[I] Upscalers.Dx12Upscaler: xess\n") is None
    again = LOG + LOG.replace("1280x800", "960x600").replace("Quality: 2", "Quality: 0")
    assert overlay.parse_optiscaler(again)["render"] == (960, 600)
    assert overlay.parse_optiscaler(again)["quality"] == "Performance"
    assert overlay.input_name(DLSS) == "DLSS" and overlay.input_name([]) == "Upscaler"
    assert overlay.input_name(DLSS + [{"family": "fsr", "name": "x"}]) == "DLSS/FSR"


def test_line_optiscaler(tmp_path):
    gdir = tmp_path / "game"
    cd = tmp_path / "cd"
    kdir = cd / "pfx" / "drive_c" / "igdext_kernels"
    kdir.mkdir(parents=True)
    gdir.mkdir()
    conf = {"INJECT": "1", "INJECT_DIR": str(gdir)}
    start = time.time() - 30
    assert overlay.line(1, start, conf, str(gdir), str(cd), str(tmp_path), DLSS) == "OptiScaler: starting"
    (gdir / "OptiScaler.log").write_text("[I] Upscalers.Dx12Upscaler: xess\n")
    assert overlay.line(1, start, conf, str(gdir), str(cd), str(tmp_path), DLSS) == \
        "no upscaler running (OptiScaler)"
    (gdir / "OptiScaler.log").write_text(LOG)
    t = os.path.getmtime(str(gdir / "OptiScaler.log"))
    dp4a = overlay.line(1, start, conf, str(gdir), str(cd), str(tmp_path), DLSS, now=t + 20)
    assert dp4a == "DLSS -> XeSS 2.0.2 (DP4a) \u00b7 Quality \u00b7 1280\u00d7800 -> 1920\u00d71200"
    (kdir / "anv_canary").write_text("x")
    xmx = overlay.line(1, start, conf, str(gdir), str(cd), str(tmp_path), DLSS)
    assert xmx.startswith("DLSS -> XeSS 2.0.2 (XMX)")


def test_line_own_xess(tree):
    paths = Paths(tree.home)
    start = time.time() - 10
    dlls = [{"family": "xess", "name": "libxess.dll", "version": "2.0.1.41"}]
    cd = tree.compatdata(1091500)
    assert overlay.line(1091500, start, {}, None, cd, paths.cache, dlls) == \
        "XeSS 2.0.1.41 (DP4a or not started) \u00b7 size n/a"
    os.makedirs(paths.cache)
    with open(os.path.join(paths.cache, "hook-1091500.log"), "w") as f:
        f.write("XESS=latest: bin/x64/libxess.dll 2.0.1.41 -> 2.0.2.68\n")
    kdir = os.path.join(cd, "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir)
    open(os.path.join(kdir, "anv_canary"), "w").close()
    assert overlay.line(1091500, start, {}, None, cd, paths.cache, dlls) == \
        "XeSS 2.0.2.68 (XMX) \u00b7 size n/a"
    assert overlay.line(1, start, {}, None, cd, paths.cache, []) == "no XeSS in this game"
    assert overlay.line(1, start, {"FSR": "xess"}, None, cd, paths.cache, []) == "FSR -> XeSS (XMX)"


def test_set_overlay_and_updater(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    os.makedirs(os.path.join(tree.root, "proc"))
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0xb082"), system_icd=sysicd,
                         proc=os.path.join(tree.root, "proc"))
    opts = "VK_DRIVER_FILES=/m/intel_icd.x86_64.json %command% --launcher-skip"
    res = games.set_overlay(ctx, 1091500, opts, True, WRAPPER)
    # the wrapper only (no XMX for this game): no XMX_STOCK_ICD
    assert res["options"] == opts.replace("%command%", ctx.paths.wrapper + " %command%")
    games.confirm(ctx, 1091500, res["options"])
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["OVERLAY"] == "1"
    assert "custom_text=decky-xess: starting" in open(overlay.config_path(ctx.paths, 1091500)).read()
    assert os.access(os.path.join(ctx.paths.bin, "decky-xess-global"), os.X_OK)
    overlay.run_updater(ctx.paths, 1091500, 99999999, tree.steam, interval=0)
    conf = open(overlay.config_path(ctx.paths, 1091500)).read()
    assert "custom_text=XeSS 2.0.1.41 (DP4a or not started) \u00b7 size n/a\n" in conf
    assert "position=bottom-right" in conf and "legacy_layout=0" in conf
    rep = report.game_report(ctx, 1091500, res["options"])
    assert rep["settings"]["overlay"] and rep["summary"]["state"] == "blocked"
    off = games.set_overlay(ctx, 1091500, res["options"], False, WRAPPER)
    assert off["options"] == opts


def test_version_logged_before_the_feature():
    log = "[I] XeSSProxy::Version XeSS Version: v2.0.2\n" + LOG.replace("[17:54:25.974684] [I] XeSSProxy::Version XeSS Version: v2.0.2\n", "")
    assert overlay.parse_optiscaler(log)["version"] == "2.0.2"
