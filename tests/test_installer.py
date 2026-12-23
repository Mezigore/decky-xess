import hashlib
import os
import shutil
import stat
import subprocess
import sys
import zipfile

import pytest

from decky_xess import gamefiles, installer, package, shims
from decky_xess.package import PACKAGE, Paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAPPER = os.path.join(ROOT, "bin", "decky-xess-run")
TOP = PACKAGE["top"]

FAKE_FILES = {
    "xmx-stock.sh": ("#!/bin/bash\nexec \"$@\"\n", 0o755),
    "layer/libVkLayer_xess_xmx.so": ("layer", 0o644),
    "layer/VkLayer_xess_xmx.json": ("{}", 0o644),
    "layer/gpu-ids.txt": ("xe3 0xb082\n", 0o644),
    "igdext64.dll": ("MZ the shim IGDEXT_TRACE", 0o644),
    "ControlLib.dll": ("MZ XESS_FG_LOG", 0o644),
    "tools/proton-hook.py": ("# hook\n", 0o644),
    "tools/cm-compile.sh": ("#!/bin/bash\n", 0o755),
    "tools/get-igc.sh": ("#!/bin/bash\nmkdir -p \"$1/igc/neo/bin\" && printf '#!/bin/sh\\n' > \"$1/igc/neo/bin/ocloc\""
                         " && chmod +x \"$1/igc/neo/bin/ocloc\"\n", 0o755),
    "tools/get-xess.sh": ("#!/bin/bash\nmkdir -p \"$1/xess\" && echo v3.0.2 > \"$1/xess/VERSION\"\n", 0o755),
}


def make_release(path, files=FAKE_FILES, extra=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo(TOP + "/"), b"")
        for rel, (text, mode) in files.items():
            info = zipfile.ZipInfo(TOP + "/" + rel)
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, text)
        for info, data in (extra or []):
            z.writestr(info, data)
    data = open(path, "rb").read()
    return dict(PACKAGE, url="https://example.invalid/" + os.path.basename(path),
                sha256=hashlib.sha256(data).hexdigest(), size=len(data))


def copy_fetch(src):
    calls = []

    def fetch(url, dest, max_size):
        calls.append(url)
        shutil.copyfile(src, dest)
    fetch.calls = calls
    return fetch


def test_setup_package(tmp_path):
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel)
    paths = Paths(str(tmp_path / "home"))
    fetch = copy_fetch(rel)
    events = []
    res = installer.setup_package(paths, WRAPPER, spec=spec, fetch=fetch, progress=lambda *e: events.append(e))
    assert events == [("Downloading xess-xmx-linux", 0, spec["size"]),
                      ("Downloading xess-xmx-linux", spec["size"], spec["size"]),
                      ("Unpacking xess-xmx-linux",), ("Intel's graphics compiler",), ("XeSS SDK",)]
    pkg = paths.pkg_dir(spec)
    assert res["dir"] == pkg and res["state"]["ready"]
    assert res["fetched"] == ["tools/get-igc.sh", "tools/get-xess.sh"]
    assert os.stat(os.path.join(pkg, "xmx-stock.sh")).st_mode & 0o111
    assert not os.stat(os.path.join(pkg, "igdext64.dll")).st_mode & 0o111
    assert os.access(paths.wrapper, os.X_OK)
    # again: the archive is reused, nothing fetched twice
    res = installer.setup_package(paths, WRAPPER, spec=spec, fetch=fetch)
    assert res["fetched"] == [] and len(fetch.calls) == 1


def test_progress_counts_bytes_against_pinned_size(tmp_path, monkeypatch):
    import io
    payload = b"x" * ((1 << 20) + 42)
    spec = dict(PACKAGE, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(installer.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(payload))
    calls = []
    for _ in range(2):  # the second call reuses the checked archive
        installer.download(spec, str(tmp_path), progress=lambda *e: calls.append(e))
    assert calls == [(n, len(payload)) for n in (0, 1 << 20, len(payload))]


def test_wrong_digest_installs_nothing(tmp_path):
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel)
    spec["sha256"] = "0" * 64
    paths = Paths(str(tmp_path / "home"))
    with pytest.raises(installer.SetupError, match="pinned 0000"):
        installer.setup_package(paths, WRAPPER, spec=spec, fetch=copy_fetch(rel))
    assert os.listdir(paths.downloads) == []
    assert not os.path.exists(paths.pkg_root)


def test_setup_repairs_missing_layer_without_fetching_again(tmp_path):
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel)
    paths = Paths(str(tmp_path / "home"))
    fetch = copy_fetch(rel)
    pkg = installer.setup_package(paths, WRAPPER, spec=spec, fetch=fetch)["dir"]
    os.unlink(os.path.join(pkg, "layer/libVkLayer_xess_xmx.so"))
    repaired = installer.setup_package(paths, WRAPPER, spec=spec, fetch=fetch)
    assert repaired["state"]["ready"] and not repaired["fetched"] and len(fetch.calls) == 1


def test_incomplete_archive_keeps_existing_copy(tmp_path):
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel, files={"xmx-stock.sh": FAKE_FILES["xmx-stock.sh"]})
    target = tmp_path / "pkg" / TOP
    target.mkdir(parents=True)
    (target / "xmx-stock.sh").write_text("old")
    with pytest.raises(installer.SetupError, match="missing in the archive"):
        installer.unpack(rel, spec, str(tmp_path / "pkg"))
    assert (target / "xmx-stock.sh").read_text() == "old"


@pytest.mark.parametrize("bad", ["../evil", "other-top/x", "/abs", "link"])
def test_unpack_refuses_odd_archives(tmp_path, bad):
    rel = str(tmp_path / "release.zip")
    if bad == "link":
        info = zipfile.ZipInfo(TOP + "/lnk")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        extra = [(info, "/etc/passwd")]
    elif bad == "../evil":
        extra = [(zipfile.ZipInfo(TOP + "/../evil"), "x")]
    else:
        extra = [(zipfile.ZipInfo(bad), "x")]
    spec = make_release(rel, extra=extra)
    with pytest.raises(installer.SetupError):
        installer.unpack(rel, spec, str(tmp_path / "pkg"))
    assert not os.path.exists(str(tmp_path / "pkg" / TOP))
    assert not os.path.exists(str(tmp_path / "evil"))


def test_failing_component_script(tmp_path):
    files = dict(FAKE_FILES)
    files["tools/get-igc.sh"] = ("#!/bin/bash\necho 'get-igc: download failed'\nexit 1\n", 0o755)
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel, files)
    paths = Paths(str(tmp_path / "home"))
    with pytest.raises(installer.SetupError, match="get-igc.sh failed.*download failed"):
        installer.setup_package(paths, WRAPPER, spec=spec, fetch=copy_fetch(rel))


def pkg_in(tree):
    return tree.package(os.path.join(tree.home, ".local", "share", "decky-xess", "pkg"))


@pytest.mark.parametrize("broken", ["{", "{}", '{"version":1,"actions":[{}]}'])
def test_corrupt_manifest_keeps_previous_copy(tmp_path, broken):
    p = tmp_path / "installed.json"
    m = installer.Manifest(str(p))
    installer.note_generated("one", "global", m)
    previous = p.read_bytes()
    installer.note_generated("two", "global", m)
    p.write_text(broken)
    for fn in (lambda: installer.Manifest(str(p)), m.save):
        with pytest.raises(installer.SetupError, match="installed.json.bak"):
            fn()
    assert p.read_text() == broken and (tmp_path / "installed.json.bak").read_bytes() == previous


def test_manifest_writers_load_under_the_same_lock(tree):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from decky_xess.sysutil import state_lock

    paths = Paths(tree.home)
    started, entered = Event(), Event()

    def second():
        started.set()
        with state_lock(paths):
            entered.set()
            installer.note_generated("watcher", "global", installer.Manifest(paths.manifest))

    with ThreadPoolExecutor() as pool:
        with state_lock(paths):
            m = installer.Manifest(paths.manifest)
            writer = pool.submit(second)
            assert started.wait(5) and not entered.wait(0.1)
            installer.note_generated("panel", "inject:42", m)
        writer.result(timeout=5)
    assert [a["path"] for a in installer.Manifest(paths.manifest).actions] == ["panel", "watcher"]


def test_state_lock_is_reentrant_in_one_thread_only(tree):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from decky_xess.sysutil import state_lock

    paths = Paths(tree.home)
    entered = Event()

    def other():
        with state_lock(paths):
            entered.set()

    with ThreadPoolExecutor() as pool:
        with state_lock(paths):
            with state_lock(paths):   # a locked function calling another: no self-deadlock
                pass
            waiting = pool.submit(other)
            assert not entered.wait(0.2)   # still held after the inner exit
        waiting.result(timeout=5)
    assert entered.is_set()


def test_shim_and_undo_proton(tree):
    pkg = pkg_in(tree)
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    f = os.path.join(tree.proton, shims.PROTON_IGDEXT)
    stock = open(f, "rb").read()
    assert installer.shim_proton(tree.proton, pkg, m) == []
    assert shims.is_shim(f) and open(f + ".stock", "rb").read() == stock
    st = shims.proton_state(tree.proton, pkg)
    assert st["igdext"] == "shim" and st["hook"] == "ours" and st["stock_backup"]
    hook = open(os.path.join(tree.proton, "user_settings.py")).read()
    assert package.HOOK_MARK in hook and os.path.join(pkg, "tools", "proton-hook.py") in hook
    compile(hook, "user_settings.py", "exec")
    # twice: nothing new
    n = len(m.actions)
    installer.shim_proton(tree.proton, pkg, m)
    assert len(m.actions) == n
    log = installer.undo(installer.Manifest(m.path), tree.proton)
    assert open(f, "rb").read() == stock and not os.path.exists(f + ".stock")
    assert not os.path.exists(os.path.join(tree.proton, "user_settings.py"))
    assert len(log) == 2 and installer.Manifest(m.path).actions == []


def test_hook_runs_the_package_hook_and_the_users_settings(tree):
    pkg = pkg_in(tree)
    with open(os.path.join(pkg, "tools", "proton-hook.py"), "w") as f:
        f.write("SETTINGS['from_hook'] = __name__\n")
    u = os.path.join(tree.proton, "user_settings.py")
    with open(u, "w") as f:
        f.write("user_settings = {'PROTON_LOG': '1'}\n")
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    installer.shim_proton(tree.proton, pkg, m)
    assert open(os.path.join(tree.proton, "user_settings.user.py")).read().startswith("user_settings = {'PROTON")
    g = {"__file__": u}
    exec(compile(open(u).read(), u, "exec"), g)
    assert g["user_settings"] == {"from_hook": "xess_xmx_hook", "PROTON_LOG": "1"}
    installer.undo(m)
    assert open(u).read() == "user_settings = {'PROTON_LOG': '1'}\n"
    assert not os.path.exists(os.path.join(tree.proton, "user_settings.user.py"))


def test_other_installs_are_left_alone(tree):
    pkg = pkg_in(tree)
    other = tree.package(os.path.join(tree.root, "other"))
    u = os.path.join(tree.proton, "user_settings.py")
    with open(u, "w") as f:
        f.write(installer.hook_text(other))
    f = os.path.join(tree.proton, shims.PROTON_IGDEXT)
    with open(f, "wb") as fh:
        fh.write(b"MZ an older shim IGDEXT_")
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    notes = installer.shim_proton(tree.proton, pkg, m)
    assert len(notes) == 2 and m.actions == []
    assert shims.proton_state(tree.proton, pkg)["hook"] == "other"


def test_proton_update_after_the_shim(tree):
    pkg = pkg_in(tree)
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    f = os.path.join(tree.proton, shims.PROTON_IGDEXT)
    installer.shim_proton(tree.proton, pkg, m)
    with open(f, "wb") as fh:
        fh.write(b"MZ Proton's new igdext")   # a Proton update puts its own file back
    installer.shim_proton(tree.proton, pkg, m)   # switching on again
    assert shims.is_shim(f) and open(f + ".stock", "rb").read() == b"MZ Proton's new igdext"
    with open(f, "wb") as fh:
        fh.write(b"MZ Proton's newer igdext")
    log = installer.undo(m)
    assert open(f, "rb").read() == b"MZ Proton's newer igdext"
    assert open(f + ".stock", "rb").read() == b"MZ Proton's new igdext"
    assert any("kept" in note and f + ".stock" in note for note in log)


def test_shim_and_undo_prefix(tree):
    pkg = pkg_in(tree)
    cd = tree.compatdata(1091500)
    sensitive = not os.path.exists(tree.home.upper())   # macOS folds case, Linux does not
    # proton-cachyos makes a second spelling with its own igdext64.dll next to Proton's template folder
    other = os.path.join(shims.system32(cd), "DriverStore" if sensitive else "driverstore",
                         "FileRepository" if sensitive else "filerepository", "IGD_FAUX.INF_1")
    os.makedirs(other)
    with open(os.path.join(other, "igdext64.dll"), "wb") as fh:
        fh.write(b"MZ prefix stock")
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    installer.shim_prefix(cd, pkg, m)
    st = shims.prefix_state(cd)
    assert st["shim"] and st["controllib"] == "package" and len(st["faux_dirs"]) == (2 if sensitive else 1)
    made = os.path.join(shims.system32(cd), "driverstore", "filerepository", "igd_faux.inf_1")
    if sensitive:
        assert os.path.isfile(os.path.join(made, package.FAUX_MARK))
    installer.undo(m, cd)
    if sensitive:
        assert not os.path.exists(made)
    assert open(os.path.join(other, "igdext64.dll"), "rb").read() == b"MZ prefix stock"
    assert not os.path.exists(os.path.join(shims.system32(cd), "ControlLib.dll"))


def test_new_driver_store_folder_is_marked_and_removed(tree):
    pkg = pkg_in(tree)
    cd = tree.compatdata(1182900)
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    installer.shim_prefix(cd, pkg, m)
    made = os.path.join(shims.system32(cd), "driverstore", "filerepository", "igd_faux.inf_1")
    assert os.path.isfile(os.path.join(made, package.FAUX_MARK)) and shims.is_shim(os.path.join(made, "igdext64.dll"))
    installer.undo(m, cd)
    assert not os.path.exists(made)


def test_prefix_not_ready(tree):
    pkg = pkg_in(tree)
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    with pytest.raises(installer.SetupError, match="start the game once"):
        installer.shim_prefix(os.path.join(tree.root, "empty-compatdata"), pkg, m)


def test_remove_package(tmp_path, tree):
    rel = str(tmp_path / "release.zip")
    spec = make_release(rel)
    paths = Paths(tree.home)
    installer.setup_package(paths, WRAPPER, spec=spec, fetch=copy_fetch(rel))
    m = installer.Manifest(paths.manifest)
    installer.shim_proton(tree.proton, paths.pkg_dir(spec), m)
    installer.shim_prefix(tree.compatdata(1091500), paths.pkg_dir(spec), m)
    log = installer.remove_package(paths, installer.Manifest(paths.manifest))
    assert not os.path.exists(paths.pkg_root) and not os.path.exists(paths.wrapper)
    assert not shims.is_shim(os.path.join(tree.proton, shims.PROTON_IGDEXT))
    assert installer.Manifest(paths.manifest).actions == [] and log


def test_hook_skips_the_swap_with_anticheat(tree, tmp_path):
    pkg = pkg_in(tree)
    with open(os.path.join(pkg, "tools", "proton-hook.py"), "w") as f:
        f.write("import os\nSETTINGS['xess'] = os.environ.get('XESS')\n")
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    installer.shim_proton(tree.proton, pkg, m)
    u = os.path.join(tree.proton, "user_settings.py")
    arena = os.path.join(tree.sdcard, "steamapps", "common", "ExampleArena")
    for game, expect in ((arena, None), (os.path.join(tree.common, "Cyberpunk 2077"), "latest")):
        os.environ.update(XESS="latest", STEAM_COMPAT_INSTALL_PATH=game)
        try:
            g = {"__file__": u}
            exec(compile(open(u).read(), u, "exec"), g)
        finally:
            os.environ.pop("XESS", None)
            os.environ.pop("STEAM_COMPAT_INSTALL_PATH", None)
        assert g["user_settings"]["xess"] == expect


def test_old_hook_of_the_plugin_brought_up_to_date(tree):
    pkg = pkg_in(tree)
    m = installer.Manifest(os.path.join(tree.root, "installed.json"))
    installer.shim_proton(tree.proton, pkg, m)
    u = os.path.join(tree.proton, "user_settings.py")
    with open(u, "w") as f:
        f.write("# xess-xmx proton hook, older plugin version\n_h = \"%s/tools/proton-hook.py\"\n" % pkg)
    m.add(dict([a for a in m.actions if a["kind"] == "hook"][0], sha256=installer.sha256_file(u)))
    installer.shim_proton(tree.proton, pkg, m)
    assert open(u).read() == installer.hook_text(pkg)
    installer.undo(m)
    assert not os.path.exists(u)


def test_hook_text_is_stable_across_processes():
    cmd = [sys.executable, "-c", "from decky_xess.installer import hook_text; print(hook_text('/pkg'))"]
    texts = [subprocess.check_output(cmd, cwd=os.path.join(ROOT, "py_modules"),
                                     env=dict(os.environ, PYTHONHASHSEED=seed)) for seed in ("1", "2")]
    assert texts[0] == texts[1]


@pytest.mark.parametrize("case", ["deep", "depth_limit", "entry_limit", "unreadable"])
def test_hook_and_panel_refuse_the_same_swaps(tmp_path, monkeypatch, case):
    root = tmp_path / "game"
    if case == "deep":
        (root / "a/b/c/d/e/f/EasyAntiCheat").mkdir(parents=True)
    elif case == "depth_limit":
        (root / "a/b/c/d/e/f/g/h/i/j/k/l/m/n/o/p/q").mkdir(parents=True)
    elif case == "entry_limit":
        (root / "a/b").mkdir(parents=True)
        monkeypatch.setattr(gamefiles, "MAX_ENTRIES", 1)
    found = gamefiles.scan(str(root))["anticheat"]
    assert found[0]["name"] == ("EasyAntiCheat" if case == "deep" else "scan incomplete")
    monkeypatch.setenv("STEAM_COMPAT_INSTALL_PATH", str(root))
    monkeypatch.setenv("XESS", "latest")
    monkeypatch.setenv("FSR", "xess")
    exec(installer.hook_text(str(tmp_path)), {"__file__": str(tmp_path / "user_settings.py")})
    assert "XESS" not in os.environ and "FSR" not in os.environ


@pytest.mark.parametrize("suffix", ["", "/", "/other", None])
def test_hook_reuses_only_this_games_clear_scan(tmp_path, monkeypatch, suffix):
    root = tmp_path / "game"
    root.mkdir()
    hook = installer.hook_text(str(tmp_path))
    monkeypatch.setenv("STEAM_COMPAT_INSTALL_PATH", str(root))
    monkeypatch.setenv("XESS", "latest")
    if suffix is None:
        monkeypatch.delenv("DECKY_XESS_ANTICHEAT_CLEAR", raising=False)
    else:
        monkeypatch.setenv("DECKY_XESS_ANTICHEAT_CLEAR", str(root) + suffix)
    scans = []
    scandir = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path: scans.append(path) or scandir(path))
    exec(hook, {"__file__": str(tmp_path / "user_settings.py")})
    assert scans == ([] if suffix == "" else [str(root)])
    assert "DECKY_XESS_ANTICHEAT_CLEAR" not in os.environ
    assert os.environ["XESS"] == "latest"


def test_hook_never_reuses_an_empty_path(tmp_path, monkeypatch):
    monkeypatch.delenv("STEAM_COMPAT_INSTALL_PATH", raising=False)
    monkeypatch.setenv("DECKY_XESS_ANTICHEAT_CLEAR", "")
    monkeypatch.setenv("FSR", "xess")
    exec(installer.hook_text(str(tmp_path)), {"__file__": str(tmp_path / "user_settings.py")})
    assert "FSR" not in os.environ
