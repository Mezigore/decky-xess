"""Installed: the seven components as they are on disk, the shared changes, one game's files and Steam settings, the
repair of one component and the removal of one unit."""

import hashlib
import os
import shutil
import zipfile

import pytest

from decky_xess import cleanup, games, globalmode, installer, inventory, optiscaler, package, pe, state, verify
from decky_xess.package import PACKAGE
from pe_builder import write_pe
from test_games import ctx  # noqa: F401
from test_installer import FAKE_FILES, WRAPPER, copy_fetch
from test_optiscaler import make_tools

AITD = 1310410


def by_id(inv):
    return {c["id"]: c for c in inv["components"]}


def complete(pkg):
    """The parts tree.package leaves out (the bridge, AMD's loader), and the SDK's DLLs with known sizes."""
    for rel, data in (("xess/libxess.dll", None), ("xess/libxess_dx11.dll", b"dx11"), ("xess/libxess_fg.dll", b"fg"),
                      ("xess/libxell.dll", b"xell"), ("dx11bridge/libxess_dx11.dll", b"bridge"),
                      ("ffx/amd_fidelityfx_loader_dx12.dll", b"loader"), ("ffx/amd_fidelityfx_upscaler_dx12.dll", b"up"),
                      ("ffx/amd_fidelityfx_framegeneration_dx12.dll", b"fg"), ("ffx/VERSION", b"FSR SDK v2.4.0\n")):
        p = os.path.join(pkg, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if data is None:
            write_pe(p, "2.0.2.68")
        else:
            with open(p, "wb") as f:
                f.write(data)


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def save(ctx, appid, **settings):
    st = state.load_game(ctx.paths, appid)
    st["settings"].update(settings)
    st["name"] = st.get("name") or {1091500: "Cyberpunk 2077", 1182900: "A Plague Tale: Requiem"}.get(appid)
    state.save_game(ctx.paths, st)
    return st


# --- the seven components ------------------------------------------------------------------------------------------

def test_no_package_nothing_installed(ctx):
    shutil.rmtree(ctx.paths.pkg_root)
    c = by_id(inventory.overview(ctx))
    assert [x["id"] for x in inventory.overview(ctx)["components"]] == list(inventory.COMPONENT_IDS)
    assert c["package"] == {"id": "package", "version": None, "bytes": None, "state": "absent", "path": None,
                            "detail": None, "repair": True, "removal": None, "update": None}
    assert c["igc"]["state"] == "absent" and not c["igc"]["repair"]   # comes with the package
    assert c["ffx"]["state"] == "optional" and not c["ffx"]["repair"] and c["ffx"]["bytes"] is None
    assert c["optiscaler"]["state"] == "absent" and c["optiscaler"]["repair"]   # absent + repair: Install
    # Game Mode needs it: required, so missing
    globalmode.save_config(globalmode.Files(ctx.paths), {"enabled": True, "pkg": None,
                                                         "driver": {"kind": "system", "icd": None}})
    c = by_id(inventory.overview(ctx))
    assert c["package"]["state"] == "missing" and c["package"]["detail"] == "Needed by Game Mode"


def test_component_states_and_versions(ctx, tree):
    pkg = ctx.paths.pkg_dir()
    complete(pkg)
    c = by_id(inventory.overview(ctx))
    assert {k: c[k]["state"] for k in c} == {"package": "installed", "igc": "installed", "sdk": "installed",
                                             "optiscaler": "absent", "optipatcher": "absent", "bridge": "installed",
                                             "ffx": "installed"}
    assert c["package"]["version"] == PACKAGE["version"] and c["package"]["update"] is None
    assert c["package"]["path"] == "~/.local/share/decky-xess/pkg/" + PACKAGE["top"]
    assert c["igc"]["version"] == "IGC 2.10.10 · ocloc 25.18.1"
    assert c["sdk"]["version"] == "3.0.2" and c["sdk"]["detail"] == "XeSS runtime 2.0.2.68"
    assert c["bridge"]["version"] == "Bundled · %s" % PACKAGE["version"]
    assert c["bridge"]["removal"] == {"unit": "package", "blocked": None}
    assert c["ffx"]["version"] == "FSR SDK v2.4.0" and c["ffx"]["removal"] == {"unit": "ffx", "blocked": None}
    assert c["igc"]["removal"] is None and c["sdk"]["removal"] is None

    # incomplete: the missing items named
    os.unlink(os.path.join(pkg, "layer", "gpu-ids.txt"))
    os.unlink(os.path.join(pkg, "xess", "libxell.dll"))
    for name in ("libigc.so.2", "libigc.so.2.10.10+18926"):
        os.unlink(os.path.join(pkg, "igc", "igc", "local", "lib", name))
    os.unlink(os.path.join(pkg, "ffx", "amd_fidelityfx_upscaler_dx12.dll"))
    os.unlink(os.path.join(pkg, "dx11bridge", "libxess_dx11.dll"))
    c = by_id(inventory.overview(ctx))
    assert c["package"]["state"] == "incomplete" and c["package"]["detail"] == "Missing: layer/gpu-ids.txt"
    assert c["sdk"]["state"] == "incomplete" and c["sdk"]["detail"] == "Missing: xess/libxell.dll\nXeSS runtime 2.0.2.68"
    assert c["igc"]["state"] == "incomplete" and c["igc"]["detail"] == "Missing: igc/igc/libigc.so"
    assert c["igc"]["version"] == "ocloc 25.18.1"
    assert c["ffx"]["state"] == "incomplete"
    # the bridge is a part of the pinned release
    assert c["bridge"]["state"] == "missing" and c["bridge"]["repair"] and c["bridge"]["removal"] is None
    shutil.rmtree(os.path.join(pkg, "xess"))
    assert by_id(inventory.overview(ctx))["sdk"]["state"] == "missing"


def test_igc_version_from_the_atlas_file_names(tmp_path):
    """The names of the 20261219 install on the Atlas (2026-12-28): IGC's library with its build number, the
    soname link, ocloc with its version."""
    igc = tmp_path / "igc"
    write(str(igc / "igc" / "local" / "lib" / "libigc.so.2.10.10+18926"), b"\x7fELF")
    os.symlink("libigc.so.2.10.10+18926", str(igc / "igc" / "local" / "lib" / "libigc.so.2"))
    write(str(igc / "neo" / "bin" / "ocloc-25.18.1"), b"#!/bin/sh\n")
    assert inventory._igc_version(str(igc)) == "IGC 2.10.10 · ocloc 25.18.1"
    os.chmod(str(igc / "neo" / "bin" / "ocloc-25.18.1"), 0o755)
    assert package.fetched_missing(str(tmp_path), "igc") == []
    assert inventory._igc_version(str(tmp_path / "none")) == "Unknown"


def test_xmx_check_and_installed_agree_on_the_sdk(ctx, tree):
    """An SDK without libxell.dll: Installed says Incomplete, the XMX check names the SDK with its repair."""
    from decky_xess import report
    globalmode.save_config(globalmode.Files(ctx.paths), {"enabled": True, "pkg": ctx.paths.pkg_dir(),
                                                         "driver": {"kind": "system", "icd": None}})
    xmx = lambda: report.game_report(ctx, 1091500, "")["checklist"][1]  # noqa: E731
    assert xmx()["text"] != "XeSS SDK is missing."
    os.unlink(os.path.join(ctx.paths.pkg_dir(), "xess", "libxell.dll"))
    ctx.invalidate()
    c = by_id(inventory.overview(ctx))
    assert c["sdk"]["state"] == "incomplete" and c["sdk"]["detail"].startswith("Missing: xess/libxell.dll")
    row = xmx()
    assert row["id"] == "xmx" and row["state"] == "fail"
    assert row["text"] == "XeSS SDK is missing." and row["action"] == "repair:sdk"
    # the compiler the same way: its library gone
    lib = os.path.join(ctx.paths.pkg_dir(), "igc", "igc", "local", "lib")
    shutil.rmtree(lib)
    ctx.invalidate()
    assert by_id(inventory.overview(ctx))["igc"]["state"] == "incomplete"
    assert xmx()["action"] == "repair:igc"


def test_ffx_not_needed_until_a_game_needs_it(ctx, tree):
    c = by_id(inventory.overview(ctx))
    assert c["ffx"]["state"] == "optional" and c["ffx"]["detail"].startswith("Not needed")
    # Cyberpunk 2077's FSR 3.1 in one amd_fidelityfx_dx12.dll, with XeSS-FG in place of its frame generation
    save(ctx, 1091500, fg=2, fsr_xess=True, install_path=os.path.join(tree.common, "Cyberpunk 2077"))
    c = by_id(inventory.overview(ctx))
    assert c["ffx"]["state"] == "missing" and "Needed by Cyberpunk 2077" in c["ffx"]["detail"]
    complete(ctx.paths.pkg_dir())
    c = by_id(inventory.overview(ctx))
    assert c["ffx"]["removal"] == {"unit": "ffx", "blocked": "Used by Cyberpunk 2077"}
    with pytest.raises(games.WriteRefused, match="Used by Cyberpunk 2077"):
        inventory.remove_component(ctx, "ffx")


def test_external_package(ctx, tree):
    shutil.rmtree(ctx.paths.pkg_root)
    tree.package(tree.home, top="xess-xmx-linux-20261219")
    c = by_id(inventory.overview(ctx))
    assert c["package"]["state"] == "external" and c["package"]["version"] == "20261219"
    assert c["package"]["path"] == "~/xess-xmx-linux-20261219"
    assert not c["package"]["repair"] and c["package"]["removal"] is None and c["package"]["bytes"] is None
    assert c["igc"]["state"] == "external" and not c["igc"]["repair"]


def test_tools_states(ctx, tree, tmp_path, monkeypatch):
    specs, fetch, runner = make_tools(tmp_path)
    monkeypatch.setattr(optiscaler, "OPTIPATCHER", dict(optiscaler.OPTIPATCHER, sha256=specs[1]["sha256"]))
    optiscaler.fetch_tools(ctx.paths, fetch=fetch, runner=runner, specs=specs)
    c = by_id(inventory.overview(ctx))
    assert c["optiscaler"]["state"] == "installed" and c["optiscaler"]["version"] == "0.9.5"
    assert c["optiscaler"]["detail"] == "Bundled XeSS 2.1.0.10"
    assert c["optipatcher"]["state"] == "installed" and c["optipatcher"]["version"] == "v0.42"
    d = optiscaler.tool_dirs(ctx.paths)
    with open(d["optipatcher"], "ab") as f:
        f.write(b"changed")
    os.unlink(os.path.join(d["optiscaler"], "fakenvapi.ini"))
    c = by_id(inventory.overview(ctx))
    assert c["optipatcher"]["state"] == "incomplete" and c["optipatcher"]["detail"] == "OptiPatcher.asi differs from v0.42."
    assert c["optiscaler"]["state"] == "incomplete" and c["optiscaler"]["detail"].startswith("Missing: fakenvapi.ini")
    # Repair puts the verified copies back, from the cached downloads
    for cid in ("optiscaler", "optipatcher"):
        reply = inventory.repair_component(ctx, cid, fetch=None, runner=runner, tool_specs=specs)
        assert reply["applies"] == "now" and reply["left"] == []
    c = by_id(inventory.overview(ctx))
    assert c["optiscaler"]["state"] == "installed" and c["optipatcher"]["state"] == "installed"


# --- bytes -------------------------------------------------------------------------------------------------------------

def test_sizer_counts_each_file_once(tmp_path):
    a = tmp_path / "a"
    write(str(a / "x"), b"x" * 100)
    os.link(str(a / "x"), str(a / "sub-x"))
    write(str(a / "nested" / "y"), b"y" * 50)
    os.symlink("x", str(a / "link"))
    b = tmp_path / "b"
    b.mkdir()
    os.link(str(a / "x"), str(b / "x"))
    s = inventory.Sizer()
    assert s.measure(str(a), skip=("nested",)) == 100
    assert s.measure(str(a / "nested")) == 50
    assert s.measure(str(b)) == 0                      # the same file, already counted
    assert inventory.Sizer().measure(str(b)) == 100
    assert s.measure(str(tmp_path / "missing")) is None


def test_component_bytes_with_shared_files(ctx):
    pkg = ctx.paths.pkg_dir()
    complete(pkg)
    # the compiler's library is the same file as the package's ControlLib.dll (a hard link)
    lib = os.path.join(pkg, "igc", "igc", "local", "lib", "libigc.so.2.10.10+18926")
    os.unlink(lib)
    os.link(os.path.join(pkg, "ControlLib.dll"), lib)
    cache = os.path.join(ctx.paths.downloads, "xess-xmx-linux-20261226.zip")
    write(cache, b"z" * 1000)
    inv = inventory.overview(ctx)
    c = by_id(inv)
    core = {"xmx-stock.sh": "#!/bin/bash\nexec \"$@\"\n", "layer/libVkLayer_xess_xmx.so": "layer",
            "layer/VkLayer_xess_xmx.json": "{}", "layer/gpu-ids.txt": "# test list\nxe3 0xb082\nxe2 0x64a0\n",
            "igdext64.dll": "MZ shim IGDEXT_TRACE", "tools/proton-hook.py": "# hook\n",
            "tools/cm-compile.sh": "#!/bin/bash\n"}                           # ControlLib.dll counted with igc
    assert c["package"]["bytes"] == sum(len(v) for v in core.values())
    assert c["igc"]["bytes"] == len("#!/bin/sh\n") + len("MZ controllib XESS_FG_LOG")
    assert c["sdk"]["bytes"] == len("v3.0.2\n") + os.path.getsize(os.path.join(pkg, "xess", "libxess.dll")) + 4 + 2 + 4
    assert c["bridge"]["bytes"] == len(b"bridge") and c["ffx"]["bytes"] == 6 + 2 + 2 + 15
    unique = set()
    total = 0
    for root, _d, files in os.walk(pkg):
        for n in files:
            st = os.lstat(os.path.join(root, n))
            # links (libigc.so.2) are not files of their own
            if not os.path.islink(os.path.join(root, n)) and (st.st_dev, st.st_ino) not in unique:
                unique.add((st.st_dev, st.st_ino))
                total += st.st_size
    assert sum(c[k]["bytes"] for k in ("package", "igc", "sdk", "bridge", "ffx")) == total
    assert inv["cached_bytes"] == 1000                 # downloads apart
    assert {"area": "download", "path": "~/.local/share/decky-xess/downloads/xess-xmx-linux-20261226.zip",
            "kind": "added", "state": "present", "backup": None, "shared": True} in inv["shared"]


# --- the update ----------------------------------------------------------------------------------------------------

def test_update_offer_and_repair_runs_the_update(ctx, tree, monkeypatch):
    new = ctx.paths.pkg_dir()
    old = os.path.join(ctx.paths.pkg_root, "xess-xmx-linux-20261219")
    os.rename(new, old)
    c = by_id(inventory.overview(ctx))
    assert c["package"]["version"] == "20261219" and c["package"]["update"] == PACKAGE["version"]
    assert c["package"]["repair"] and c["package"]["detail"] == "Update available: %s" % PACKAGE["version"]
    assert c["bridge"]["state"] == "absent" and not c["bridge"]["repair"]
    assert c["bridge"]["detail"] == "Update xess-xmx-linux to get it."
    with pytest.raises(games.WriteRefused, match="Update xess-xmx-linux first"):
        inventory.repair_component(ctx, "bridge")
    calls = []

    def setup(c, wrapper_src, **kw):
        calls.append(kw)
        tree.package(ctx.paths.pkg_root)
        return {"dir": new, "switch": {"ok": False, "error": "Game Mode keeps xess-xmx-linux-20261219: check failed"}}
    monkeypatch.setattr(games, "setup_package", setup)
    globalmode.save_config(globalmode.Files(ctx.paths), {"enabled": True, "pkg": old,
                                                         "driver": {"kind": "system", "icd": None}})
    reply = inventory.repair_component(ctx, "package")
    assert len(calls) == 1 and calls[0]["spec"] == PACKAGE
    assert reply == {"applies": "restart", "affected": ["~/.local/share/decky-xess/pkg/" + PACKAGE["top"]],
                     "left": ["Game Mode keeps xess-xmx-linux-20261219: check failed",
                              "xess-xmx-linux 20261219 (in use until Game Mode restarts)"]}
    c = by_id(inventory.overview(ctx))
    assert c["package"]["update"] is None and "Release 20261219 stays until nothing uses it." in c["package"]["detail"]


# --- repair --------------------------------------------------------------------------------------------------------

@pytest.fixture
def release(ctx, tmp_path):
    """The pinned release from a verified archive, as setup_package leaves it, with its bridge."""
    shutil.rmtree(ctx.paths.pkg_root)
    files = dict(FAKE_FILES, **{"dx11bridge/libxess_dx11.dll": ("MZ bridge", 0o644)})
    path = str(tmp_path / "release.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo(PACKAGE["top"] + "/"), b"")
        for rel, (data, mode) in files.items():
            info = zipfile.ZipInfo(PACKAGE["top"] + "/" + rel)
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, data)
    data = open(path, "rb").read()
    spec = dict(PACKAGE, url="https://example.invalid/release.zip", sha256=hashlib.sha256(data).hexdigest(),
                size=len(data))
    installer.setup_package(ctx.paths, WRAPPER, spec=spec, fetch=copy_fetch(path), lib_dirs=())
    return {"spec": spec, "zip": path, "pkg": ctx.paths.pkg_dir()}


def test_repair_core_from_the_verified_archive(ctx, release):
    pkg, spec = release["pkg"], release["spec"]
    ids = os.path.join(pkg, "layer", "gpu-ids.txt")
    with open(ids, "w") as f:
        f.write("broken\n")
    os.unlink(os.path.join(pkg, "tools", "cm-compile.sh"))
    os.chmod(os.path.join(pkg, "xmx-stock.sh"), 0o644)
    write(os.path.join(pkg, "notes.txt"))                        # not the archive's: stays
    ocloc = os.path.join(pkg, "igc", "neo", "bin", "ocloc")
    inode = os.stat(ocloc).st_ino
    bridge = os.path.join(pkg, "dx11bridge", "libxess_dx11.dll")
    os.unlink(bridge)                                            # a part of its own: not the core's repair
    fetch = copy_fetch(release["zip"])
    reply = inventory.repair_component(ctx, "package", spec=spec, fetch=fetch)
    assert reply["applies"] == "now" and reply["left"] == []
    assert reply["affected"] == ["layer/gpu-ids.txt", "tools/cm-compile.sh", "xmx-stock.sh"]
    assert fetch.calls == []                                     # the cached archive, checked again
    assert open(ids).read() == "xe3 0xb082\n" and os.access(os.path.join(pkg, "xmx-stock.sh"), os.X_OK)
    assert os.path.isfile(os.path.join(pkg, "notes.txt")) and os.stat(ocloc).st_ino == inode
    assert not os.path.exists(bridge)
    assert not [n for n in os.listdir(ctx.paths.pkg_root) if n.startswith(".")]
    assert inventory.repair_component(ctx, "bridge", spec=spec, fetch=fetch)["affected"] == [
        "dx11bridge/libxess_dx11.dll"]
    assert open(bridge, "rb").read() == b"MZ bridge"


def test_repair_fails_safely_when_the_download_fails(ctx, release):
    pkg, spec = release["pkg"], release["spec"]
    ids = os.path.join(pkg, "layer", "gpu-ids.txt")
    with open(ids, "w") as f:
        f.write("broken\n")
    shutil.rmtree(ctx.paths.downloads)                           # no cached copy

    def bad(url, dest, max_size):
        with open(dest, "wb") as f:
            f.write(b"not the release")
    with pytest.raises(installer.SetupError, match="nothing was installed"):
        inventory.repair_component(ctx, "package", spec=spec, fetch=bad)
    with pytest.raises(installer.SetupError, match="nothing was installed"):
        inventory.repair_component(ctx, "bridge", spec=spec, fetch=bad)
    assert open(ids).read() == "broken\n"
    assert open(os.path.join(pkg, "dx11bridge", "libxess_dx11.dll"), "rb").read() == b"MZ bridge"
    assert not [n for n in os.listdir(ctx.paths.pkg_root) if n.startswith(".")]
    assert not os.listdir(ctx.paths.downloads)


def test_repair_fetched_part_is_staged(ctx, release):
    pkg = release["pkg"]
    script = os.path.join(pkg, "tools", "get-xess.sh")
    with open(script, "w") as f:
        f.write("#!/bin/bash\nmkdir -p \"$1/xess\" && echo v3.0.2 > \"$1/xess/VERSION\"\n"
                "for l in libxess libxess_dx11 libxess_fg libxell; do echo $l > \"$1/xess/$l.dll\"; done\n")
    os.unlink(os.path.join(pkg, "xess", "VERSION"))
    assert by_id(inventory.overview(ctx))["sdk"]["state"] == "incomplete"
    assert inventory.repair_component(ctx, "sdk")["affected"] == ["xess/"]
    assert by_id(inventory.overview(ctx))["sdk"]["state"] == "installed"
    # a failing download (the script stops before writing): the installed copy stays as it was
    with open(script, "w") as f:
        f.write("#!/bin/bash\necho '!! download failed (nothing was changed)'; exit 1\n")
    os.unlink(os.path.join(pkg, "xess", "libxell.dll"))
    with pytest.raises(installer.SetupError, match="download failed"):
        inventory.repair_component(ctx, "sdk")
    assert sorted(os.listdir(os.path.join(pkg, "xess"))) == ["VERSION", "libxess.dll", "libxess_dx11.dll",
                                                             "libxess_fg.dll"]
    # a script that leaves a part out: not put in place
    with open(script, "w") as f:
        f.write("#!/bin/bash\nmkdir -p \"$1/xess\" && echo v3.0.2 > \"$1/xess/VERSION\"\n")
    with pytest.raises(installer.SetupError, match="missing xess/libxess.dll"):
        inventory.repair_component(ctx, "sdk")
    assert os.path.isfile(os.path.join(pkg, "xess", "libxess_fg.dll"))
    assert not [n for n in os.listdir(pkg) if n.startswith(".repair")]


def test_repair_refusals(ctx):
    state.save_plugin_settings(ctx.paths, {"read_only": True})
    with pytest.raises(games.WriteRefused, match="read-only"):
        inventory.repair_component(ctx, "sdk")
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    with pytest.raises(ValueError):
        inventory.repair_component(ctx, "everything")
    shutil.rmtree(ctx.paths.pkg_root)
    with pytest.raises(games.WriteRefused, match="Set up xess-xmx-linux first"):
        inventory.repair_component(ctx, "igc")


# --- removal -------------------------------------------------------------------------------------------------------

def test_remove_blocked_and_allowed(ctx, tree, tmp_path):
    specs, fetch, runner = make_tools(tmp_path)
    optiscaler.fetch_tools(ctx.paths, fetch=fetch, runner=runner, specs=specs)
    save(ctx, 1182900, inject=True, optipatcher=True, inject_dir=os.path.join(tree.common, "APlagueTaleRequiem", "x64"))
    c = by_id(inventory.overview(ctx))
    assert c["optiscaler"]["removal"] == {"unit": "optiscaler", "blocked": "Used by A Plague Tale: Requiem"}
    assert c["optipatcher"]["removal"]["blocked"] == "Used by A Plague Tale: Requiem"
    assert c["package"]["removal"]["blocked"] == "Used by A Plague Tale: Requiem"
    for unit in ("optiscaler", "optipatcher", "package"):
        with pytest.raises(games.WriteRefused, match="Used by A Plague Tale: Requiem"):
            inventory.remove_component(ctx, unit)
    save(ctx, 1182900, optipatcher=False)
    tools = os.path.join(ctx.paths.base, "tools")
    reply = inventory.remove_component(ctx, "optipatcher")
    assert reply["applies"] == "now" and reply["left"] == []
    assert reply["affected"] == ["~/.local/share/decky-xess/tools/OptiPatcher-v0.42"]   # its test download has another name
    assert sorted(os.listdir(tools)) == ["OptiScaler-0.9.5"]
    assert os.path.isdir(optiscaler.tool_dirs(ctx.paths)["optiscaler"])   # the other unit stays
    # Game Mode uses the package
    globalmode.save_config(globalmode.Files(ctx.paths), {"enabled": True, "pkg": ctx.paths.pkg_dir(),
                                                         "driver": {"kind": "system", "icd": None}})
    save(ctx, 1182900, inject=False)
    assert by_id(inventory.overview(ctx))["package"]["removal"]["blocked"] == "Used by Game Mode"
    with pytest.raises(games.WriteRefused, match="Used by Game Mode"):
        inventory.remove_component(ctx, "package")
    globalmode.save_config(globalmode.Files(ctx.paths), {"enabled": False, "pkg": None,
                                                         "driver": {"kind": "system", "icd": None}})
    state.remove_game(ctx.paths, 1182900)
    os.unlink(state.game_path(ctx.paths, 1182900))
    assert inventory.remove_component(ctx, "optiscaler")["applies"] == "now"
    assert not os.path.exists(tools)
    assert inventory.remove_component(ctx, "package")["affected"] == ["~/.local/share/decky-xess/pkg"]
    assert not os.path.exists(ctx.paths.pkg_root)
    with pytest.raises(ValueError):
        inventory.remove_component(ctx, "igc")      # part of the package, not a unit of its own


def test_remove_refuses_a_unit_in_use(ctx, tree):
    complete(ctx.paths.pkg_dir())
    ffx = os.path.join(ctx.paths.pkg_dir(), "ffx")
    d = os.path.join(tree.root, "proc", "4321")
    os.makedirs(d)
    with open(os.path.join(d, "maps"), "w") as f:
        f.write("7f00 r-xp 0 0 %s/amd_fidelityfx_loader_dx12.dll\n" % ffx)
    with pytest.raises(games.WriteRefused, match="Close it first"):
        inventory.remove_component(ctx, "ffx")
    shutil.rmtree(d)
    inventory.remove_component(ctx, "ffx")
    assert not os.path.exists(ffx)


# --- one game ------------------------------------------------------------------------------------------------------

def alone(ctx, tree, api=None):
    """Alone in the Dark with OptiScaler set up for DirectX 12 only (as the plugin did before both APIs), its
    original libxess.dll replaced, the prefix shimmed and a later run in DirectX 11."""
    root = os.path.join(tree.common, "Alone in the Dark")
    folder = os.path.join(root, "AloneInTheDark", "Binaries", "Win64")
    write(os.path.join(tree.steam, "steamapps", "appmanifest_%d.acf" % AITD),
          ('"AppState"\n{\n\t"appid"\t\t"%d"\n\t"name"\t\t"Alone in the Dark"\n\t"StateFlags"\t\t"4"\n'
           '\t"installdir"\t\t"Alone in the Dark"\n}\n' % AITD).encode())
    write(os.path.join(folder, "AloneInTheDark-Win64-Shipping.exe"), b"MZ D3D12CreateDevice\0")
    write_pe(os.path.join(folder, "libxess.dll"), "1.3.0.0")
    st = state.load_game(ctx.paths, AITD)
    st.update(name="Alone in the Dark", install_path=root,
              options={"original": "", "applied": ctx.paths.wrapper + " %command%", "pending": None, "added": None,
                       "had_command": False, "removing": None})
    st["settings"].update(inject=True, inject_dir=folder, inject_exe="AloneInTheDark-Win64-Shipping.exe",
                          install_path=root)
    state.save_game(ctx.paths, st)
    m = installer.Manifest(ctx.paths.manifest)
    sc = optiscaler.scope(AITD)
    src = os.path.join(tree.root, "src")
    write(os.path.join(src, "OptiScaler.dll"), b"MZ opti")
    write_pe(os.path.join(src, "libxess.dll"), "2.0.2.68")
    installer.put_file(os.path.join(src, "OptiScaler.dll"), os.path.join(folder, "dxgi.dll"), sc, m)
    installer.put_text("[Upscalers]\nDx12Upscaler=xess\n", os.path.join(folder, "OptiScaler.ini"), sc, m)
    installer.put_file(os.path.join(src, "libxess.dll"), os.path.join(folder, "libxess.dll"), sc, m)
    installer.note_generated(os.path.join(folder, "OptiScaler.log"), sc, m)
    installer.note_generated(os.path.join(folder, "fakenvapi.log"), sc, m)
    write(os.path.join(folder, "OptiScaler.log"), b"log")
    cd = tree.compatdata(AITD)
    faux = os.path.join(cd, "pfx", "drive_c", "windows", "system32", "DriverStore", "FileRepository")
    os.makedirs(faux, exist_ok=True)
    installer.shim_prefix(cd, ctx.paths.pkg_dir(), m)
    if api:
        verify.save_result(ctx.paths, {"appid": AITD, "status": "fallback", "api": api, "time": 1.0,
                                       "setup": {"exe": "AloneInTheDark-Win64-Shipping.exe"}})
    return folder


def test_game_files_from_the_manifest(ctx, tree):
    folder = alone(ctx, tree, api="dx11")
    with open(os.path.join(folder, "dxgi.dll"), "ab") as f:
        f.write(b"changed by another tool")
    game = inventory.overview(ctx, AITD, None, None)["game"]
    rel = os.path.join("AloneInTheDark", "Binaries", "Win64")
    files = [f for f in game["files"] if f["area"] == "game"]
    assert files == [
        {"area": "game", "path": os.path.join(rel, "dxgi.dll"), "kind": "added", "state": "modified", "backup": None,
         "shared": False},
        {"area": "game", "path": os.path.join(rel, "OptiScaler.ini"), "kind": "added", "state": "present",
         "backup": None, "shared": False},
        {"area": "game", "path": os.path.join(rel, "libxess.dll"), "kind": "replaced", "state": "present",
         "backup": os.path.join(rel, "libxess.dll.decky-xess-orig"), "shared": False},
        {"area": "game", "path": os.path.join(rel, "OptiScaler.log"), "kind": "generated", "state": "present",
         "backup": None, "shared": False},
        # needed (the game ran DirectX 11), never written
        {"area": "game", "path": os.path.join(rel, optiscaler.BRIDGE), "kind": "required", "state": "missing",
         "backup": None, "shared": False},
    ]
    prefix = [f for f in game["files"] if f["area"] == "prefix"]
    assert {f["kind"] for f in prefix} == {"added"} and all(not f["shared"] for f in prefix)
    assert any(f["path"].endswith("igd_faux.inf_1/igdext64.dll") for f in prefix)
    assert prefix[0]["path"].startswith("~/.local/share/Steam/steamapps/compatdata/%d/" % AITD)
    assert game["remove_blocked"] is None
    # the bridge written: no longer only required
    installer.put_file(os.path.join(folder, "dxgi.dll"), os.path.join(folder, optiscaler.BRIDGE),
                       optiscaler.scope(AITD), installer.Manifest(ctx.paths.manifest))
    game = inventory.overview(ctx, AITD, None, None)["game"]
    names = {(os.path.basename(f["path"]), f["kind"]) for f in game["files"] if f["area"] == "game"}
    assert (optiscaler.BRIDGE, "added") in names and (optiscaler.BRIDGE, "required") not in names


def test_game_proton_files_are_shared(ctx, tree):
    installer.shim_proton(tree.proton, ctx.paths.pkg_dir(), installer.Manifest(ctx.paths.manifest))
    game = inventory.overview(ctx, 1091500, "", "proton_experimental")["game"]
    proton = [f for f in game["files"] if f["area"] == "proton"]
    assert {(os.path.basename(f["path"]), f["kind"], f["shared"]) for f in proton} == {
        ("igdext64.dll", "replaced", True), ("user_settings.py", "added", True)}
    shared = inventory.overview(ctx)["shared"]
    assert {f["area"] for f in shared} == {"proton"}


def test_steam_changes(ctx, tree):
    st = {"options": None, "driver": None, "compat": None}
    oc = lambda st, now: inventory.options_change(ctx, dict(st), now)  # noqa: E731
    assert oc(st, None) == {"before": None, "now": None, "pending": None, "state": "unreadable", "changes": []}
    assert oc(st, "") == {"before": "", "now": "", "pending": None, "state": "unchanged", "changes": []}
    assert oc(st, "-novid")["state"] == "unchanged"
    assert oc(st, "VK_DRIVER_FILES=/x.json %command%")["state"] == "manual"   # set in Steam, kept
    wrapper = ctx.paths.wrapper + " %command%"
    applied = {"options": {"original": "", "applied": wrapper, "pending": None, "added": None, "had_command": False,
                           "removing": None}}
    assert oc(applied, wrapper) == {"before": "", "now": wrapper, "pending": None, "state": "applied",
                                    "changes": ["XeSS launch helper"]}
    assert oc(applied, wrapper + " -novid")["state"] == "applied"           # other words added since: still ours
    assert oc(applied, "-novid")["state"] == "modified"                     # the helper taken out in Steam
    pending = {"options": dict(applied["options"], pending=wrapper + " -x")}
    assert oc(pending, wrapper) == {"before": "", "now": wrapper, "pending": wrapper + " -x", "state": "pending",
                                    "changes": ["XeSS launch helper"]}
    by_hand = {"options": {"original": None, "applied": wrapper, "pending": None, "added": None, "had_command": True,
                           "removing": None}}
    assert oc(by_hand, wrapper)["state"] == "manual"
    drv = {"driver": {"choice": "main", "token": "VK_DRIVER_FILES=/m.json", "original": "-novid",
                      "applied": "VK_DRIVER_FILES=/m.json %command% -novid", "pending": None, "removing": None}}
    assert oc(drv, "VK_DRIVER_FILES=/m.json %command% -novid") == {
        "before": "-novid", "now": "VK_DRIVER_FILES=/m.json %command% -novid", "pending": None, "state": "applied",
        "changes": ["Mesa main"]}
    assert oc(drv, "VK_DRIVER_FILES=/s.json %command% -novid")["state"] == "modified"
    # both: the options from before the first edit
    both = dict(applied, driver=dict(drv["driver"], original=wrapper))
    assert oc(both, "VK_DRIVER_FILES=/m.json " + wrapper)["before"] == ""

    pc = lambda compat, tool: inventory.proton_change(ctx, {"compat": compat}, tool)  # noqa: E731
    assert pc(None, None) == {"before": None, "now": None, "pending": None, "state": "unreadable", "changes": []}
    assert pc(None, "") == {"before": "", "now": "", "pending": None, "state": "unchanged", "changes": []}
    compat = {"previous": "", "set": "proton_experimental"}
    assert pc(compat, "proton_experimental") == {"before": "", "now": "Proton Experimental", "pending": None,
                                                 "state": "applied", "changes": ["Proton Experimental"]}
    assert pc(compat, "proton_11")["state"] == "modified"                   # changed in Steam: kept
    assert pc(compat, None)["state"] == "unreadable"
    assert pc({"previous": "proton_11", "set": "proton_experimental"}, "")["before"] == "Proton 11.0"


# --- Remove changes for this game ----------------------------------------------------------------------------------

def test_remove_changes_for_one_game(ctx, tree):
    folder = alone(ctx, tree, api="dx11")
    games.remember_compat(ctx, AITD, "", "proton_experimental")
    other = save(ctx, 1091500, overlay=True)   # another game's record: untouched
    plague_file = os.path.join(tree.common, "APlagueTaleRequiem", "x64", "dxgi.dll")
    m = installer.Manifest(ctx.paths.manifest)
    write(os.path.join(tree.root, "src", "p"), b"MZ p")
    installer.put_file(os.path.join(tree.root, "src", "p"), plague_file, optiscaler.scope(1182900), m)
    with pytest.raises(games.WriteRefused, match="Only this game"):
        cleanup.remove_everything_plan(ctx, {"1091500": {"options": ""}}, only_appid=AITD)
    plan = cleanup.remove_everything_plan(ctx, None, AITD)["steps"]
    assert [(s["step"], s["appid"], s["needs_options"], s["needs_tool"]) for s in plan] == [
        ("game", AITD, True, True)]
    now = ctx.paths.wrapper + " %command%"
    current = {str(AITD): {"options": now, "tool": "proton_experimental"}}
    step = cleanup.remove_everything_plan(ctx, current, AITD)["steps"][0]
    assert step["options_reset"] == "" and step["compat_reset"] == ""

    # Steam has not taken the restore yet: nothing removed
    unconfirmed = {str(AITD): dict(current[str(AITD)], updated=step["updated"])}
    out = cleanup.remove_everything_finish(ctx, unconfirmed, None, AITD)
    assert out["ok"] is False and out["left"] == [AITD] and "unconfirmed" in out["error"]
    assert os.path.isfile(os.path.join(folder, "dxgi.dll")) and os.path.isfile(state.game_path(ctx.paths, AITD))
    with pytest.raises(games.WriteRefused, match="Only this game"):
        cleanup.remove_everything_finish(ctx, dict(unconfirmed, **{"1091500": {}}), None, AITD)

    with open(os.path.join(folder, "OptiScaler.ini"), "a") as f:
        f.write("; changed in OptiScaler's menu\n")
    with open(os.path.join(folder, "dxgi.dll"), "ab") as f:
        f.write(b"changed by another tool")
    confirmed = {str(AITD): {"updated": step["updated"], "options": "", "tool": ""}}
    out = cleanup.remove_everything_finish(ctx, confirmed, None, AITD)
    assert out["ok"] and out["left"] == [] and not out["restart_needed"]
    assert out["kept"] == ["kept %s (changed since)" % os.path.join(folder, "dxgi.dll")]
    # the game's own files: back to before (the changed dxgi.dll stays: never recorded as replaced, it was added)
    assert sorted(os.listdir(folder)) == ["AloneInTheDark-Win64-Shipping.exe", "dxgi.dll", "libxess.dll"]
    assert pe.file_version(os.path.join(folder, "libxess.dll")) == "1.3.0.0"
    assert not os.path.exists(state.game_path(ctx.paths, AITD))
    assert verify.saved_result(ctx.paths, AITD)["api"] == "dx11"            # the run history stays
    assert not any(cleanup._prefix_of(a["path"]) == AITD for a in installer.Manifest(ctx.paths.manifest).actions)
    # everything else stays: another game's files and record, the package, the tools
    assert os.path.isfile(plague_file) and state.load_game(ctx.paths, 1091500)["settings"]["overlay"]
    assert other["settings"]["overlay"] and os.path.isfile(os.path.join(ctx.paths.pkg_dir(), "xmx-stock.sh"))
    with pytest.raises(games.WriteRefused, match="No changes to remove"):
        cleanup.remove_everything_plan(ctx, None, AITD)


def test_remove_game_keeps_a_proton_others_use(ctx, tree):
    m = installer.Manifest(ctx.paths.manifest)
    installer.shim_proton(tree.proton, ctx.paths.pkg_dir(), m)
    for appid in (1091500, 1182900):
        st = state.load_game(ctx.paths, appid)
        st["settings"]["xmx"] = True
        st.update(proton_dir=tree.proton, compatdata=tree.compatdata(appid), name=str(appid))
        state.save_game(ctx.paths, st)
    own, kept = cleanup.game_actions(ctx, m, 1091500, state.load_game(ctx.paths, 1091500))
    assert own == [] and kept == ["Proton - Experimental: igdext64.dll (used by 1182900)",
                                  "Proton - Experimental: user_settings.py (used by 1182900)"]
    os.unlink(state.game_path(ctx.paths, 1182900))
    own, kept = cleanup.game_actions(ctx, m, 1091500, state.load_game(ctx.paths, 1091500))
    assert len(own) == 2 and kept == []


def test_repair_proton(ctx, tree):
    from decky_xess import shims
    with pytest.raises(games.WriteRefused, match="Turn on XMX first"):
        inventory.repair_proton(ctx, 1091500, "", "proton_experimental")
    on = games.enable(ctx, 1091500, "", {}, WRAPPER)
    games.confirm(ctx, 1091500, on["options"])
    igdext = os.path.join(tree.proton, shims.PROTON_IGDEXT)
    # a Proton update puts its own igdext64.dll back
    write_pe(igdext, "1.0.0.1")
    os.unlink(igdext + ".stock")
    assert shims.proton_state(tree.proton)["igdext"] == "stock"
    with pytest.raises(games.WriteRefused, match="close the game"):
        inventory.repair_proton(ctx, 1091500, on["options"], "proton_experimental", running=True)
    reply = inventory.repair_proton(ctx, 1091500, on["options"], "proton_experimental")
    assert reply == {"applies": "next_launch", "left": [], "affected": ["Proton Experimental"]}
    assert shims.proton_state(tree.proton)["igdext"] == "shim" and os.path.isfile(igdext + ".stock")
    st = state.load_game(ctx.paths, 1091500)
    assert st["proton_dir"] == tree.proton
    # the restored file is recorded: undo puts Proton's own back
    files = inventory.overview(ctx, 1091500, on["options"], "proton_experimental")["game"]["files"]
    assert {"area": "proton", "path": "~/.local/share/Steam/steamapps/common/Proton - Experimental/" +
            shims.PROTON_IGDEXT, "kind": "replaced", "state": "present",
            "backup": "~/.local/share/Steam/steamapps/common/Proton - Experimental/" + shims.PROTON_IGDEXT + ".stock",
            "shared": True} in files
    # another install's hook: nothing written
    with open(os.path.join(tree.proton, "user_settings.py"), "w") as f:
        f.write("# xess-xmx proton hook\n_hook = '/elsewhere/tools/proton-hook.py'\n")
    with pytest.raises(games.WriteRefused, match="another xess-xmx-linux"):
        inventory.repair_proton(ctx, 1091500, on["options"], "proton_experimental")
    with pytest.raises(games.WriteRefused, match="isn't installed"):
        inventory.repair_proton(ctx, 1091500, on["options"], "proton_9")
