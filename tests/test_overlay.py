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
    assert overlay.parse_optiscaler(LOG + "ReleaseFeature\n") is None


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
        "waiting for DLSS/FSR"
    log = gdir / "OptiScaler.log"
    log.write_text(LOG)
    tail = overlay.OptiLog()

    def read(t):
        return overlay.line(1, start, conf, str(gdir), str(cd), str(tmp_path), DLSS, now=start + t, tail=tail)

    # The shared NGX CreateFeature name and a DLSS library do not tell us the input.
    assert read(1) == "XeSS 2.0.2 · checking · 1280×800 -> 1920×1200"
    assert tail.offset == len(LOG)
    with log.open("a") as f:
        f.write("[I] Active Input: DL")
    assert "DLSS" not in read(4)
    with log.open("a") as f:
        f.write("SS\n[I] continued activity\n")
    assert read(10) == "DLSS -> XeSS 2.0.2 · DP4a · 1280×800 -> 1920×1200"
    assert tail.created == start + 1 and tail.offset == log.stat().st_size
    (kdir / "anv_canary").write_text("x")
    assert read(11).startswith("DLSS -> XeSS 2.0.2 · XMX")
    (kdir / "compile_failed_heap.txt").touch()
    assert "DP4a" in read(12)
    log.write_text("[I] Creating new xess upscaler\n")
    assert read(13) == "XeSS · DP4a"
    (kdir / "compile_failed_heap.txt").unlink()
    (kdir / "anv_canary").unlink()
    assert read(14) == "XeSS · checking"
    with log.open("a") as f:
        f.write("ReleaseFeature\n")
    assert read(15) == "waiting for DLSS/FSR"


def test_line_names_an_upscaler_other_than_xess(tmp_path):
    from test_optiscaler import ALONE_IN_THE_DARK, NO_FEATURE, XESS_DX11
    gdir = tmp_path / "game"
    gdir.mkdir()
    conf = {"INJECT": "1", "INJECT_DIR": str(gdir)}
    start = time.time() - 30
    log = gdir / "OptiScaler.log"

    def read(text):
        log.write_text(text)
        return overlay.line(1, start, conf, str(gdir), None, str(tmp_path), DLSS, now=start + 1)
    assert read(NO_FEATURE) == "waiting for DLSS/FSR"
    assert read(ALONE_IN_THE_DARK) == "FSR 2.2 · not XeSS · 1279×800 -> 1920×1200"
    assert read(ALONE_IN_THE_DARK + "[I] Active Input: DLSS\n") == \
        "DLSS -> FSR 2.2 · not XeSS · 1279×800 -> 1920×1200"
    assert read(XESS_DX11) == "XeSS · checking · 1279×800 -> 1920×1200"
    text = overlay.mangohud_config(read(ALONE_IN_THE_DARK))
    assert "custom_text=FSR 2.2 · not XeSS" in text and text.encode("latin-1")


def test_overlay_fits_atlas_even_with_input_version_and_resolutions():
    conf = overlay.mangohud_config("DLSS -> XeSS 2.0.2.68 · checking · 1280×800 -> 1920×1200")
    props = dict(line.split("=", 1) for line in conf.splitlines() if "=" in line)
    assert props["font_size"] == "18" and props["background_alpha"] == "0.6"
    assert 0 < int(props["width"]) <= 1920 * 0.4


def test_line_own_xess(tree):
    paths = Paths(tree.home)
    start = time.time() - 10
    dlls = [{"family": "xess", "name": "libxess.dll", "version": "2.0.1.41"}]
    cd = tree.compatdata(1091500)
    assert overlay.line(1091500, start, {}, None, cd, paths.cache, dlls) == \
        "XeSS 2.0.1.41 · checking"
    os.makedirs(paths.cache)
    with open(os.path.join(paths.cache, "hook-1091500.log"), "w") as f:
        f.write("XESS=latest: bin/x64/libxess.dll 2.0.1.41 -> 2.0.2.68\n")
    kdir = os.path.join(cd, "pfx", "drive_c", "igdext_kernels")
    os.makedirs(kdir)
    open(os.path.join(kdir, "anv_canary"), "w").close()
    assert overlay.line(1091500, start, {}, None, cd, paths.cache, dlls) == \
        "XeSS 2.0.2.68 · XMX"
    assert overlay.line(1, start, {}, None, cd, paths.cache, []) == "XeSS not detected"


def test_fsr_line_waits_for_this_launch_and_both_providers(tmp_path):
    start = time.time() - 1
    hook = tmp_path / "hook-1.log"
    args = (1, start, {"FSR": "xess", "XESS_FG": "3"}, None, None, str(tmp_path))
    hook.write_text("FSR: . FidelityFX 3.1 in one DLL -> AMD's loader, upscaler XeSS SR, frame generation XeSS-FG\n")
    assert overlay.line(*args) == "FSR -> XeSS (+FG 3×) · checking"
    with hook.open("a") as f:
        f.write("== new launch | FSR=xess\n")
    assert overlay.line(*args) == "FSR -> XeSS requested"
    with hook.open("a") as f:
        f.write("FSR: amd_fidelityfx_upscaler_dx12.dll -> XeSS SR\n")
    assert overlay.line(*args) == "FSR -> XeSS · checking"
    with hook.open("a") as f:
        f.write("FSR: amd_fidelityfx_framegeneration_dx12.dll -> XeSS-FG\n")
    assert overlay.line(*args) == "FSR -> XeSS (+FG 3×) · checking"
    os.utime(hook, (start - 1, start - 1))
    assert overlay.line(*args) == "FSR -> XeSS requested"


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
    assert "custom_text=XeSS 2.0.1.41 · checking\n" in conf
    assert "position=bottom-right" in conf and "legacy_layout=0" in conf
    rep = report.game_report(ctx, 1091500, res["options"])
    assert rep["settings"]["overlay"] and rep["checklist"][1]["text"] == "Couldn't check Game Mode."
    off = games.set_overlay(ctx, 1091500, res["options"], False, WRAPPER)
    assert off["options"] == opts


def test_version_logged_before_the_feature():
    log = "[I] XeSSProxy::Version XeSS Version: v2.0.2\n" + LOG.replace("[17:54:25.974684] [I] XeSSProxy::Version XeSS Version: v2.0.2\n", "")
    assert overlay.parse_optiscaler(log)["version"] == "2.0.2"
