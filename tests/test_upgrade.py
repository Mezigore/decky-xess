"""An update of xess-xmx-linux over the plugin's older release: a folder of its own, everything that names the older
one moved over after the session check, the older one removed once nothing uses it."""

import hashlib
import os
import zipfile

import pytest

from conftest import elf_header
from decky_xess import drivers, games, globalmode, installer, package, report, shims, state, sysutil
from decky_xess.package import PACKAGE
from test_globalmode import Systemd
from test_installer import FAKE_FILES, WRAPPER, copy_fetch

OLD = "xess-xmx-linux-20261219"
NEW = PACKAGE["top"]


class Runner(Systemd):
    """The package's fetch scripts for real, systemctl and vulkaninfo answered."""

    def __call__(self, cmd, timeout=0, env=None, cwd=None):
        if cmd[0] == "bash":
            self.calls.append((cmd, {}))
            return sysutil.run(cmd, timeout=60)
        return super().__call__(cmd, timeout, env, cwd)


def release(tmp, top, extra):
    path = os.path.join(str(tmp), top + ".zip")
    files = dict(FAKE_FILES, **extra)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo(top + "/"), b"")
        for rel, (data, mode) in files.items():
            info = zipfile.ZipInfo(top + "/" + rel)
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, data)
    data = open(path, "rb").read()
    return path, dict(PACKAGE, version=top[-8:], top=top, url="https://example.invalid/%s.zip" % top,
                      sha256=hashlib.sha256(data).hexdigest(), size=len(data))


@pytest.fixture
def u(tree, tmp_path):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    proc = os.path.join(tree.root, "proc")
    os.makedirs(proc)
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0xb082"), system_icd=sysicd,
                         proc=proc)
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    rel = tmp_path / "releases"
    rel.mkdir()
    old_zip, old_spec = release(rel, OLD, {
        "igdext64.dll": ("MZ the old shim IGDEXT_TRACE", 0o644),
        "ControlLib.dll": ("MZ old XESS_FG_LOG", 0o644),
        "lib/mesa-stock-26.3.2/libvulkan_intel.so": (elf_header() + b"\0Mesa 26.3.2\0", 0o755)})
    new_zip, new_spec = release(rel, NEW, {
        "igdext64.dll": ("MZ the new shim IGDEXT_TRACE", 0o644),
        "ControlLib.dll": ("MZ new XESS_FG_LOG", 0o644),
        "lib/mesa-stock-26.3.3/libvulkan_intel.so": (elf_header() + b"\0Mesa 26.3.3\0", 0o755),
        "lib/bundled/libSPIRV-Tools.so": ("spirv", 0o755)})
    # the device today: 20261219 with XMX for every game on its unpatched 26.3.2 build, one game with XMX of its own
    games.setup_package(ctx, WRAPPER, spec=old_spec, fetch=copy_fetch(old_zip), runner=Runner())
    old = ctx.paths.pkg_dir(old_spec)
    assert package.installed_dir(ctx.paths) == old
    games.global_enable(ctx, {"kind": "package", "icd": "stock-26.3.2"}, runner=Systemd())
    on = games.enable(ctx, 1091500, "", {}, WRAPPER)
    games.confirm(ctx, 1091500, on["options"])
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["PKG"] == old
    return {"ctx": ctx, "old": old, "new": ctx.paths.pkg_dir(), "new_zip": new_zip, "new_spec": new_spec,
            "proc": proc, "f": globalmode.Files(ctx.paths)}


def steam(u, env):
    p = os.path.join(u["proc"], "4242")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, "comm"), "w") as f:
        f.write("steam\n")
    with open(os.path.join(p, "environ"), "wb") as f:
        f.write(b"".join(("%s=%s" % kv).encode() + b"\0" for kv in env.items()))


def test_upgrade_moves_everything_then_prunes(u, tree):
    ctx, old, new, f = u["ctx"], u["old"], u["new"], u["f"]
    steam(u, globalmode.read_status(f)["vars"])                 # Game Mode runs on the older release
    assert games.global_status(ctx)["package"]["outdated"] is True
    runner = Runner()
    res = games.setup_package(ctx, WRAPPER, spec=u["new_spec"], fetch=copy_fetch(u["new_zip"]), runner=runner,
                              lib_dirs=())
    assert res["dir"] == new and res["fetched"] == [] and not [c for c in runner.calls if c[0][0] == "bash"]
    assert res["reused"] == ["igc from %s" % OLD, "xess from %s" % OLD]
    ocloc = os.path.join("igc", "neo", "bin", "ocloc")
    assert os.stat(os.path.join(new, ocloc)).st_ino == os.stat(os.path.join(old, ocloc)).st_ino
    assert res["prepared"] == ["lib/deps/libSPIRV-Tools.so from %s/lib/bundled/libSPIRV-Tools.so" % new]
    assert res["switch"]["ok"], res["switch"]

    cfg = globalmode.load_config(f)
    assert cfg["pkg"] == new and cfg["driver"] == {"kind": "stable", "icd": None} and cfg["enabled"]
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["PKG"] == new
    shim = open(os.path.join(new, "igdext64.dll"), "rb").read()
    assert open(os.path.join(tree.proton, shims.PROTON_IGDEXT), "rb").read() == shim
    assert open(os.path.join(tree.proton, shims.PROTON_IGDEXT + ".stock"), "rb").read() != shim   # Proton's own
    assert shims.hook_package(os.path.join(tree.proton, "user_settings.py")) == new
    pfx = shims.prefix_state(tree.compatdata(1091500))
    assert all(open(os.path.join(dd, "igdext64.dll"), "rb").read() == shim for dd in pfx["faux_dirs"])
    m = installer.Manifest(ctx.paths.manifest)
    assert all(sysutil.sha256_file(a["path"]) == a["sha256"] for a in m.actions
               if a["kind"] in ("replace", "create", "hook") and os.path.exists(a["path"]) and a.get("sha256"))
    env = open(f.session_env).read()
    assert "VK_ADD_LAYER_PATH='%s/layer'" % new in env and drivers.stable_icd(ctx.paths) in env
    st = games.global_status(ctx)
    assert st["restart_needed"] and st["driver_restart_needed"] and st["package"]["outdated"] is False

    # Steam still runs with the older release: it stays until Game Mode restarted
    assert res["pruned"] == [] and os.path.isdir(old)
    steam(u, globalmode.read_status(f)["vars"])
    pruned = games.refresh_runtime(ctx, Systemd())["pruned"]
    assert pruned == ["removed " + old, "removed " + os.path.join(f.run, "intel_icd.stock-26.3.2.json"),
                      "removed " + os.path.join(ctx.paths.downloads, OLD + ".zip")]
    assert not os.path.exists(old) and os.path.isfile(os.path.join(new, ocloc))
    assert games.global_status(ctx)["restart_needed"] is False
    # undo still works with the new files
    off = games.global_disable(ctx, runner=Systemd())
    assert off["ok"] and shims.proton_state(tree.proton)["igdext"] == "shim"     # the game's own XMX keeps it


def test_failed_check_keeps_the_older_release(u):
    ctx, old, new, f = u["ctx"], u["old"], u["new"], u["f"]
    res = games.setup_package(ctx, WRAPPER, spec=u["new_spec"], fetch=copy_fetch(u["new_zip"]),
                              runner=Runner((1, "ERROR_INITIALIZATION_FAILED")), lib_dirs=())
    assert res["switch"]["ok"] is False and "vulkaninfo failed" in res["switch"]["error"]
    cfg = globalmode.load_config(f)
    assert cfg["pkg"] == old and cfg["driver"] == {"kind": "package", "icd": "stock-26.3.2"}
    assert state.read_conf(state.conf_path(ctx.paths, 1091500))["PKG"] == old
    assert res["pruned"] == [] and os.path.isdir(old) and os.path.isdir(new)


def test_unreadable_proc_keeps_older_release(u, tree):
    ctx = u["ctx"]
    ctx.proc = os.path.join(tree.root, "no-proc")
    res = games.setup_package(ctx, WRAPPER, spec=u["new_spec"], fetch=copy_fetch(u["new_zip"]), runner=Runner(),
                              lib_dirs=())
    assert res["switch"]["ok"] and res["pruned"] == [] and os.path.isdir(u["old"])
    ctx.proc = u["proc"]
    with sysutil.state_lock(ctx.paths):
        assert games.prune_packages(ctx)[0] == "removed " + u["old"]
