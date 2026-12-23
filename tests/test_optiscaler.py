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
    write_pe(os.path.join(d, "x64", "APlagueTaleRequiem_x64.exe"), "1.0.0.0", extra=b"\0" * 50000)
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


@pytest.mark.parametrize("other", ["dxgi.dll", "OptiScaler.ini", "winmm.dll"])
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
