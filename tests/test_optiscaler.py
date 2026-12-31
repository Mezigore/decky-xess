import hashlib
import os
import zipfile

import pytest

from decky_xess import installer, optiscaler
from decky_xess.package import Paths
from pe_builder import build_pe, write_pe

INI = """; header
[Upscalers]
; Select Upscaler for Dx12 games
Dx12Upscaler=auto\r
VulkanUpscaler=auto

[FrameGen]
; Enables Frame Generation
Enabled=auto
FGInput=auto
FGOutput=auto

[DLSS]
Enabled=auto

[Spoofing]
; Dxgi=true would be a comment
DxgiBlacklist=auto
Dxgi=auto

[Plugins]
Path=auto
LoadAsiPlugins=auto

[Log]
LogToFile=auto
LogLevel=auto
"""


def test_set_ini_keeps_everything_else():
    out = optiscaler.ini_for(INI, optipatcher=True)
    assert optiscaler.ini_value(out, "Upscalers", "Dx12Upscaler") == "xess"
    assert optiscaler.ini_value(out, "FrameGen", "Enabled") == "false"
    assert optiscaler.ini_value(out, "DLSS", "Enabled") == "auto"          # same key, other section
    assert optiscaler.ini_value(out, "Spoofing", "Dxgi") == "false"
    assert optiscaler.ini_value(out, "Spoofing", "DxgiBlacklist") == "auto"
    assert optiscaler.ini_value(out, "Plugins", "LoadAsiPlugins") == "true"
    assert optiscaler.ini_value(out, "Log", "LogLevel") == "2"
    assert "; Dxgi=true would be a comment" in out and "Dx12Upscaler=xess\r\n" in out
    assert len(out.splitlines()) == len(INI.splitlines())
    added = optiscaler.set_ini("[A]\nx=1\n", "B", "y", "2")
    assert added == "[A]\nx=1\n[B]\ny=2\n"
    assert optiscaler.set_ini("[A]\nx=1\n", "a", "z", "3") == "[A]\nz=3\nx=1\n"


def make_tools(tmp_path):
    """A stand-in for OptiScaler's archive (a zip; the test's 7z is a function) and OptiPatcher."""
    arc = str(tmp_path / "Optiscaler_test.7z")
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("OptiScaler.dll", b"MZ optiscaler")
        z.writestr("OptiScaler.ini", INI)
        z.writestr("libxess.dll", build_pe("2.1.0.10"))
        z.writestr("fakenvapi.dll", b"MZ fakenvapi")
        z.writestr("fakenvapi.ini", "[fakenvapi]\nenable_logs=1\nenable_trace_logs=0\n")
        z.writestr("Licenses/XeSS_LICENSE.txt", "license")
    asi = tmp_path / "OptiPatcher_test.asi"
    asi.write_bytes(b"MZ patcher")

    def spec(path, top):
        data = open(path, "rb").read()
        return {"name": top, "version": "t", "url": "https://example.invalid/" + os.path.basename(path),
                "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "top": top}

    def fetch(url, dest, max_size):
        src = arc if url.endswith(".7z") else str(asi)
        with open(src, "rb") as a, open(dest, "wb") as b:
            b.write(a.read())

    def runner(cmd, timeout=0, env=None, cwd=None):
        assert cmd[:4] == ["7z", "x", "-y", "-bd"]
        with zipfile.ZipFile(cmd[5]) as z:
            z.extractall(cmd[4][2:])
        return 0, "Everything is Ok"
    return (spec(arc, "OptiScaler-0.9.5"), spec(str(asi), "OptiPatcher-v0.42")), fetch, runner


def tools(tree, tmp_path):
    paths = Paths(tree.home)
    specs, fetch, runner = make_tools(tmp_path)
    st = optiscaler.fetch_tools(paths, fetch=fetch, runner=runner, specs=specs)
    assert st["optiscaler"] and st["optipatcher"] and st["libxess"] == "2.1.0.10"
    return paths


def plague(tree):
    d = os.path.join(tree.common, "APlagueTaleRequiem")
    # DirectX 12 only, like the game
    write_pe(os.path.join(d, "x64", "APlagueTaleRequiem_x64.exe"), "1.0.0.0", extra=b"D3D12CreateDevice\0" + b"\0" * 50000)
    write_pe(os.path.join(d, "x64", "CrashReporter.exe"), "1.0.0.0", extra=b"\0" * 90000)
    write_pe(os.path.join(d, "Launcher.exe"), "1.0.0.0")
    return d


def test_exe_candidates(tree):
    d = plague(tree)
    c = optiscaler.exe_candidates(d)
    assert c[0]["dir"] == "x64" and c[0]["exe"] == "APlagueTaleRequiem_x64.exe"
    assert not any("Crash" in x["exe"] or "Launcher" in x["exe"] for x in c)
    ue = os.path.join(tree.root, "ue")
    write_pe(os.path.join(ue, "Big.exe"), "1.0.0.0", extra=b"\0" * 90000)
    write_pe(os.path.join(ue, "Game", "Binaries", "Win64", "Game-Win64-Shipping.exe"), "1.0.0.0")
    assert optiscaler.exe_candidates(ue)[0]["dir"] == os.path.join("Game", "Binaries", "Win64")


def test_inject_and_undo(tree, tmp_path):
    paths = tools(tree, tmp_path)
    d = plague(tree)
    gdir = os.path.join(d, "x64")
    before = sorted(os.listdir(gdir))
    m = installer.Manifest(paths.manifest)
    res = optiscaler.inject(paths, 1182900, d, "x64", [], True, m)
    assert res["dir"] == os.path.realpath(gdir)
    assert open(os.path.join(gdir, "dxgi.dll"), "rb").read() == b"MZ optiscaler"
    ini = open(os.path.join(gdir, "OptiScaler.ini")).read()
    assert optiscaler.ini_value(ini, "Spoofing", "Dxgi") == "false"
    assert optiscaler.ini_value(ini, "Plugins", "LoadAsiPlugins") == "true"
    assert os.path.isfile(os.path.join(gdir, "plugins", "OptiPatcher.asi"))
    assert optiscaler.injected_dir(m, 1182900) == os.path.realpath(gdir)
    # again: nothing new, the game's folder counts as ours
    n = len(m.actions)
    optiscaler.inject(paths, 1182900, d, "x64", [], True, m)
    assert len(m.actions) == n
    # OptiScaler writes its log and changes its ini (its menu): both go at undo
    with open(os.path.join(gdir, "OptiScaler.log"), "w") as f:
        f.write("[info] XeSS init ok\n[info] something else\n[error] spoof failed\n")
    with open(os.path.join(gdir, "OptiScaler.ini"), "a") as f:
        f.write("; saved by the menu\n")
    s = optiscaler.log_summary(gdir)
    assert s["xess"] and len(s["lines"]) == 2
    optiscaler.uninject(installer.Manifest(paths.manifest), 1182900)
    assert sorted(os.listdir(gdir)) == before


def test_log_summary_finds_the_upscaler_under_loadlibrary_noise(tmp_path):
    # Alone in the Dark, 2026-12-29: XeSS created through the DX11 bridge in the first seconds, then 13 MB of
    # nvapi64.dll LoadLibrary lines until the game closed.
    gdir = str(tmp_path)
    head = ("[01:34:34.909248] [I] XeSSProxy::InitXeSSDx11 LoadResult: true\n"
            "[01:34:38.063825] [I] NVSDK_NGX_D3D11_Init_Ext AppId: 4919\n"
            "[01:34:38.455145] [I] NVSDK_NGX_D3D11_CreateFeature Creating new xess feature\n"
            "[01:34:38.455239] [I] IFeature::SetInitParameters Render Resolution: 1279x800, "
            "Display Resolution 1920x1200, Quality: 2\n"
            # the bridge's own D3D12 upscaler, logged right after the game's D3D11 feature
            "[01:34:38.712984] [I] NVSDK_NGX_D3D12_Init_with_ProjectID InEngineVersion: 0.9.5\n"
            "[01:34:38.731950] [I] NVSDK_NGX_D3D12_CreateFeature Creating new xess upscaler\n")
    noise = "[01:35:00.000000] [I] LibraryLoadHooks::LoadLibraryCheckW Overrided nvapi64.dll call!\n"
    with open(os.path.join(gdir, "OptiScaler.log"), "w") as f:
        f.write(head)
        f.write(noise * 20000)
        f.write("[01:39:09.950044] [I] Unloading OptiScaler\n")
    assert os.path.getsize(os.path.join(gdir, "OptiScaler.log")) > 1 << 20
    s = optiscaler.log_summary(gdir)
    assert s["upscaler"] and s["created"]["xess"] and s["ngx_init"]
    assert s["api"] == "dx11"
    assert not any("Overrided" in ln for ln in s["lines"])


def test_game_libxess_kept_or_replaced(tree, tmp_path):
    paths = tools(tree, tmp_path)
    d = plague(tree)
    lib = os.path.join(d, "x64", "libxess.dll")
    write_pe(lib, "3.0.2.0")
    m = installer.Manifest(paths.manifest)
    res = optiscaler.inject(paths, 1182900, d, "x64", [], False, m)
    assert "the game's libxess.dll 3.0.2.0 kept" in res["files"]
    optiscaler.uninject(m, 1182900)
    write_pe(lib, "1.3.0.0")
    old = open(lib, "rb").read()
    optiscaler.inject(paths, 1182900, d, "x64", [], False, m)
    assert optiscaler.pe.file_version(lib) == "2.1.0.10"
    optiscaler.uninject(m, 1182900)
    assert open(lib, "rb").read() == old and not os.path.exists(lib + ".decky-xess-orig")


def test_game_libxess_unknown_version_kept(tree, tmp_path):
    paths = tools(tree, tmp_path)
    d = plague(tree)
    lib = os.path.join(d, "x64", "libxess.dll")
    with open(lib, "wb") as f:
        f.write(b"unknown version")
    m = installer.Manifest(paths.manifest)
    res = optiscaler.inject(paths, 1182900, d, "x64", [], False, m)
    assert any("unknown version" in note and "kept" in note for note in res["files"])
    assert open(lib, "rb").read() == b"unknown version" and not os.path.exists(lib + ".decky-xess-orig")


def test_missing_patcher_offers_setup_without_unpacking_again(tree, tmp_path):
    paths = tools(tree, tmp_path)
    os.unlink(optiscaler.tool_dirs(paths)["optipatcher"])
    assert not optiscaler.tools_state(paths)["optiscaler"]
    specs, fetch, _ = make_tools(tmp_path)
    repaired = optiscaler.fetch_tools(paths, fetch, runner=lambda *a, **kw: pytest.fail("unpacked twice"), specs=specs)
    assert repaired["optiscaler"] and repaired["optipatcher"]
    os.unlink(os.path.join(repaired["optiscaler"], "fakenvapi.ini"))
    assert not optiscaler.tools_state(paths)["optiscaler"]


def test_reapply_recreates_missing_recorded_ini(tree, tmp_path):
    paths = tools(tree, tmp_path)
    d = plague(tree)
    m = installer.Manifest(paths.manifest)
    args = (paths, 1182900, d, "x64", [], True, m, {"fakenvapi": True})
    optiscaler.inject(*args)
    count = len(m.actions)
    for name in ("OptiScaler.ini", "fakenvapi.ini"):
        ini = os.path.join(d, "x64", name)
        original = open(ini).read()
        os.unlink(ini)
        optiscaler.inject(*args)
        assert open(ini).read() == original and len(m.actions) == count


@pytest.mark.parametrize("other", ["dxgi.dll", "OptiScaler.ini", "winmm.dll", "nvapi64.dll", "fakenvapi.ini"])
def test_refuses_other_tools(tree, tmp_path, other):
    paths = tools(tree, tmp_path)
    d = plague(tree)
    with open(os.path.join(d, "x64", other), "w") as f:
        f.write("someone else's")
    m = installer.Manifest(paths.manifest)
    with pytest.raises(installer.SetupError, match="another OptiScaler or proxy"):
        optiscaler.inject(paths, 1182900, d, "x64", [], False, m)
    assert m.actions == []


def test_refuses_anticheat_and_missing_tools(tree, tmp_path):
    d = plague(tree)
    paths = Paths(tree.home)
    m = installer.Manifest(paths.manifest)
    with pytest.raises(installer.SetupError, match="set up OptiScaler"):
        optiscaler.inject(paths, 1182900, d, "x64", [], False, m)
    with pytest.raises(installer.SetupError, match="anti-cheat"):
        optiscaler.inject(paths, 1182900, d, "x64", [{"name": "EasyAntiCheat", "path": "x"}], False, m)
    with pytest.raises(installer.SetupError, match="not found"):
        optiscaler.inject(paths, 1182900, d, "../..", [], False, m)


def test_bad_archive(tree, tmp_path):
    paths = Paths(tree.home)
    specs, fetch, _runner = make_tools(tmp_path)
    with pytest.raises(installer.SetupError, match="unpacking OptiScaler failed"):
        optiscaler.fetch_tools(paths, fetch=fetch, runner=lambda *a, **k: (2, "ERROR: Data Error"), specs=specs)
    assert not os.path.exists(optiscaler.tool_dirs(paths)["optiscaler"])


def test_plan_from_profile_and_exe(tmp_path):
    gow = tmp_path / "GoW.exe"
    gow.write_bytes(b"MZ" + b"\0" * 100 + b"D3D11CreateDevice\0")
    p = optiscaler.plan_for(str(gow), 1593500)
    assert p["profile"] and p["dx11"] and p["fakenvapi"] and not p["spoof"]
    assert optiscaler.plan_for(str(gow), 1593500, spoof=True)["spoof"] is True
    other = tmp_path / "Other.exe"
    other.write_bytes(b"MZ" + b"x" * (4 << 20) + b"NVSDK_NGX_D3D11_Init\0NVAPI64.DLL\0")   # across a chunk
    p = optiscaler.plan_for(str(other))
    assert p["dx11"] and p["fakenvapi"] and not p["profile"] and not p["spoof"]
    sl = tmp_path / "Sl.exe"
    sl.write_bytes(b"MZ NVSDK_NGX_D3D12_Init nvapi64.dll sl.interposer.dll D3D12CreateDevice")
    p = optiscaler.plan_for(str(sl))
    assert p["api"] == "dx12" and not p["fakenvapi"] and p["ini"] == []
    # GPU spoofing always with fakenvapi, Streamline or not (Alone in the Dark, 2026-12-31)
    assert optiscaler.plan_for(str(sl), spoof=True)["fakenvapi"] is True
    # The Callisto Protocol: FSR 2 exported by the executable, auto exposure for XeSS (its profile)
    cp = tmp_path / "TheCallistoProtocol-Win64-Shipping.exe"
    cp.write_bytes(b"MZ D3D12CreateDevice\0ffxFsr2ContextCreate\0ffxFsr2ContextDispatch\0")
    p = optiscaler.plan_for(str(cp))
    assert p["found"]["ffx_fsr2"] and not p["found"]["ffx_fsr3"] and p["api"] == "dx12" and p["profile"]
    ini = optiscaler.ini_for(INI, False, extra=p["ini"])
    assert optiscaler.ini_value(ini, "InitFlags", "AutoExposure") == "true"
    assert optiscaler.ini_value(ini, "Spoofing", "Dxgi") == "false"


def test_inject_dx11_with_fakenvapi_and_bridge(tree, tmp_path):
    paths = tools(tree, tmp_path)
    bridge = tmp_path / "libxess_dx11.dll"
    bridge.write_bytes(build_pe("2.0.2.68"))
    d = plague(tree)
    gdir = os.path.join(d, "x64")
    before = sorted(os.listdir(gdir))
    m = installer.Manifest(paths.manifest)
    plan = {"dx11": True, "fakenvapi": True, "spoof": False}
    with pytest.raises(installer.SetupError, match="D3D11 bridge"):
        optiscaler.inject(paths, 1593500, d, "x64", [], False, m, plan, None)
    optiscaler.inject(paths, 1593500, d, "x64", [], False, m, plan, str(bridge))
    ini = open(os.path.join(gdir, "OptiScaler.ini")).read()
    assert optiscaler.ini_value(ini, "Upscalers", "Dx11Upscaler") == "xess"
    assert optiscaler.ini_value(ini, "Spoofing", "Dxgi") == "false"
    for f in ("fakenvapi.dll", "fakenvapi.ini", "libxess_dx11.dll"):
        assert os.path.isfile(os.path.join(gdir, f))
    with open(os.path.join(gdir, "fakenvapi.ini"), "a") as f:   # trace logs switched on by hand
        f.write("enable_trace_logs=1\n")
    open(os.path.join(gdir, "fakenvapi.log"), "w").close()
    optiscaler.uninject(m, 1593500)
    assert sorted(os.listdir(gdir)) == before
    spoof = optiscaler.ini_for(INI, False, spoof=True)
    assert optiscaler.ini_value(spoof, "Spoofing", "Dxgi") == "true"


def test_spoofing_brings_fakenvapi_and_prune_takes_it_out(tree, tmp_path):
    """A plan with spoofing and fakenvapi off (a Streamline game spoofed by the user's choice) still gets it."""
    paths = tools(tree, tmp_path)
    d = plague(tree)
    gdir = os.path.join(d, "x64")
    m = installer.Manifest(paths.manifest)
    res = optiscaler.inject(paths, 1182900, d, "x64", [], False, m, {"fakenvapi": False, "spoof": True})
    assert "fakenvapi.dll, fakenvapi.ini" in res["files"]
    assert open(os.path.join(gdir, "fakenvapi.dll"), "rb").read() == b"MZ fakenvapi"
    recorded = [a["path"] for a in m.scoped(optiscaler.scope(1182900))]
    assert os.path.join(os.path.realpath(gdir), "fakenvapi.ini") in recorded
    off = {"fakenvapi": False, "spoof": False, "dx11": False}
    optiscaler.prune(m, 1182900, os.path.realpath(gdir), dict(off, spoof=True), False)
    assert os.path.isfile(os.path.join(gdir, "fakenvapi.dll"))
    optiscaler.prune(m, 1182900, os.path.realpath(gdir), off, False)
    assert not os.path.exists(os.path.join(gdir, "fakenvapi.dll"))
    assert not os.path.exists(os.path.join(gdir, "fakenvapi.ini"))


# OptiScaler's log of Alone in the Dark (2024, Unreal Engine 4.27) on the Atlas, 2026-12-28: injected for DX12 only,
# the game ran DirectX 11 and OptiScaler created its default DX11 upscaler, FSR 2.2
ALONE_IN_THE_DARK = r"""[17:21:38.326905] [I] Upscalers.Dx12Upscaler: xess
[17:21:38.475848] [I] XeSSProxy::InitXeSS Loaded from G:\...\Binaries\Win64\libxess.dll
[17:21:38.477507] [I] XeSSProxy::InitXeSSDx11 LoadResult: false
[17:21:40.456856] [I] DxgiFactoryHooks::CreateSwapChainForHwnd Failed to get ID3D12CommandQueue from pDevice, creating Dx11 swapchain!
[17:21:42.640010] [I] NVSDK_NGX_D3D11_Init_Ext SDK: 15
[17:22:01.054940] [I] NVSDK_NGX_D3D11_CreateFeature HandleId: 1000000
[17:22:01.054948] [I] NVSDK_NGX_D3D11_CreateFeature Creating new fsr22 feature
[17:22:01.055029] [I] IFeature::SetInitParameters Render Resolution: 1279x800, Display Resolution 1920x1200, Quality: 2
"""
# the same game with the bridge: XeSS in DirectX 11
XESS_DX11 = """[I] Upscalers.Dx11Upscaler: xess
[I] XeSSProxy::InitXeSSDx11 LoadResult: true
[I] NVSDK_NGX_D3D11_CreateFeature Creating new xess feature
[I] IFeature::SetInitParameters Render Resolution: 1279x800, Display Resolution 1920x1200, Quality: 2
"""
NO_FEATURE = "\n".join(ALONE_IN_THE_DARK.splitlines()[:5]) + "\n"
UE4 = b"MZ D3D11CreateDevice\0D3D12CreateDevice\0"


def test_plan_for_both_apis(tmp_path):
    def plan(name, data):
        (tmp_path / name).write_bytes(data)
        return optiscaler.plan_for(str(tmp_path / name))
    # Unreal Engine 4: both names in the executable, DirectX 11 by default
    p = plan("AloneInTheDark-Win64-Shipping.exe", UE4)
    assert p["api"] == "dx11+dx12" and p["api_text"] == "DX11 + DX12" and p["dx11"] and not p["profile"]
    p = plan("Unknown.exe", b"MZ nothing to tell")
    assert p["api"] == "dx11+dx12" and p["dx11"]
    p = plan("Dx12Only.exe", b"MZ D3D12CreateDevice\0")
    assert p["api"] == "dx12" and p["api_text"] == "DX12" and not p["dx11"]
    p = plan("Dx11Only.exe", b"MZ D3D11CreateDevice\0")
    assert p["api"] == "dx11" and p["api_text"] == "DX11" and p["dx11"]
    # profiles stay authoritative
    assert plan("GoW.exe", UE4)["api"] == "dx11"
    p = plan("HorizonZeroDawn.exe", UE4)
    assert p["api"] == "dx12" and not p["dx11"]


def test_inject_both_apis(tree, tmp_path):
    paths = tools(tree, tmp_path)
    bridge = tmp_path / "libxess_dx11.dll"
    bridge.write_bytes(b"MZ bridge")
    d = plague(tree)
    gdir = os.path.join(d, "x64")
    m = installer.Manifest(paths.manifest)
    exe = os.path.join(gdir, "AloneInTheDark-Win64-Shipping.exe")
    with open(exe, "wb") as f:
        f.write(UE4)
    plan = optiscaler.plan_for(exe)
    res = optiscaler.inject(paths, 1310410, d, "x64", [], False, m, plan, str(bridge))
    ini = open(os.path.join(gdir, "OptiScaler.ini")).read()
    assert optiscaler.ini_value(ini, "Upscalers", "Dx11Upscaler") == "xess"
    assert optiscaler.ini_value(ini, "Upscalers", "Dx12Upscaler") == "xess"
    for f in ("dxgi.dll", "OptiScaler.ini", "libxess.dll"):
        assert os.path.isfile(os.path.join(gdir, f))
    assert open(os.path.join(gdir, "libxess_dx11.dll"), "rb").read() == b"MZ bridge"
    assert "libxess_dx11.dll (xess-xmx-linux's D3D11 bridge)" in res["files"]
    # the bridge is the plugin's own: reapplying is no conflict
    optiscaler.inject(paths, 1310410, d, "x64", [], False, m, plan, str(bridge))
    optiscaler.uninject(m, 1310410)
    assert not os.path.exists(os.path.join(gdir, "libxess_dx11.dll"))


def test_refuses_a_foreign_bridge(tree, tmp_path):
    paths = tools(tree, tmp_path)
    bridge = tmp_path / "libxess_dx11.dll"
    bridge.write_bytes(b"MZ bridge")
    d = plague(tree)
    theirs = os.path.join(d, "x64", "libxess_dx11.dll")
    with open(theirs, "wb") as f:
        f.write(b"the game's own")
    m = installer.Manifest(paths.manifest)
    assert optiscaler.foreign(os.path.join(d, "x64"), [], bridge=True) == ["libxess_dx11.dll"]
    with pytest.raises(installer.SetupError, match="its own libxess_dx11.dll"):
        optiscaler.inject(paths, 1310410, d, "x64", [], False, m, {"dx11": True}, str(bridge))
    assert m.actions == [] and open(theirs, "rb").read() == b"the game's own"
    # DirectX 12 alone leaves it alone
    assert optiscaler.foreign(os.path.join(d, "x64"), []) == []
    optiscaler.inject(paths, 1310410, d, "x64", [], False, m, {"dx11": False})
    assert open(theirs, "rb").read() == b"the game's own"


def test_created_upscaler_names_a_fallback():
    c = optiscaler.created_upscaler(ALONE_IN_THE_DARK)
    assert c == {"name": "fsr22", "label": "FSR 2.2", "xess": False, "api": "dx11", "reason": "bridge"}
    assert optiscaler.fallback_text(c) == "OptiScaler used FSR 2.2, not XeSS (DirectX 11 without the bridge)"
    assert optiscaler.created_upscaler(XESS_DX11)["xess"]
    assert optiscaler.created_upscaler(NO_FEATURE) is None
    # XeSS asked for, its library not loaded: GetFeature puts FSR 2.2 in place without logging it
    silent = XESS_DX11.replace("LoadResult: true", "LoadResult: false")
    assert optiscaler.created_upscaler(silent)["name"] == "fsr22"
    dx12 = ("[I] NVSDK_NGX_D3D12_CreateFeature Creating new xess upscaler\n"
            "[E] FeatureProvider_Dx12::ChangeFeature init failed with xess feature\n"
            "[I] FeatureProvider_Dx12::ChangeFeature Creating new fsr21 upscaler\n"
            "[I] creating new DLSSD feature\n")
    c = optiscaler.created_upscaler(dx12)
    assert (c["name"], c["api"], c["reason"]) == ("fsr21", "dx12", "init")
    assert optiscaler.fallback_text(c) == "OptiScaler used FSR 2.1, not XeSS (XeSS did not start)"
    assert optiscaler.fallback_text(dict(c, reason=None)) == "OptiScaler used FSR 2.1, not XeSS"


def test_observed_api_from_this_runs_log():
    # Alone in the Dark ran DirectX 11 although injected for DX12: its created FSR 2.2 says so
    assert optiscaler.observed_api(ALONE_IN_THE_DARK, optiscaler.created_upscaler(ALONE_IN_THE_DARK)) == "dx11"
    # no feature created: OptiScaler's D3D11 calls and the DX11 swap chain alone
    assert optiscaler.observed_api(NO_FEATURE + "[I] NVSDK_NGX_D3D11_Init_Ext SDK: 15\n") == "dx11"
    assert optiscaler.observed_api("[I] NVSDK_NGX_D3D12_Init_Ext SDK: 15\n") == "dx12"
    # both, or neither: unknown, never a guess
    assert optiscaler.observed_api("[I] NVSDK_NGX_D3D12_Init\n[I] NVSDK_NGX_D3D11_Init\n") is None
    assert optiscaler.observed_api("[I] Upscalers.Dx12Upscaler: xess\n") is None


def test_proton_dxvk_that_hides_intel(tmp_path):
    from decky_xess import shims
    for name, data, hides in (("old", b"Detected XeSS usage, hiding Intel GPU Vendor", True),
                              ("new", b"Detected XeSS usage ... Failed to get XeSS version info", False),
                              ("none", b"plain dxgi", False)):
        d = tmp_path / name / os.path.dirname(shims.DXVK_DXGI)
        d.mkdir(parents=True)
        (d / "dxgi.dll").write_bytes(b"MZ " + data)
        assert shims.dxvk_hides_intel(str(tmp_path / name)) is hides
    assert shims.dxvk_hides_intel(str(tmp_path / "missing")) is False
    hzd = tmp_path / "HorizonZeroDawn.exe"
    hzd.write_bytes(b"MZ D3D12CreateDevice")
    assert optiscaler.plan_for(str(hzd))["spoof"] is True
