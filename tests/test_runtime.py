import asyncio
import fcntl
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from decky_xess import games, globalmode, installer, report, shims, state
from test_globalmode import Systemd
from test_main import load_plugin


def snapshot(root):
    return {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in Path(root).rglob("*") if p.is_file()}


@pytest.fixture
def older(tree):
    ctx = report.Context(tree.home, steam_root=tree.steam)
    paths = ctx.paths
    f = globalmode.Files(paths)
    pkg = tree.package(paths.pkg_root)
    globalmode.save_config(f, {"enabled": True, "pkg": pkg})
    globalmode.install_units(f, tree.steam, games.PY_MODULES)
    Path(f.service_unit).write_text("old service\n")
    Path(f.cli).write_text("# old CLI\n")
    Path(f.lib, "decky_xess/gamefiles.py").write_text("# before anticheat()\n")
    Path(paths.wrapper).write_text("# old wrapper\n")
    m = installer.Manifest(paths.manifest)
    hook = Path(tree.proton, "user_settings.py")
    hook.write_text('# xess-xmx proton hook, older plugin version\n_h = "%s/tools/proton-hook.py"\n' % pkg)
    m.add({"kind": "hook", "scope": "global", "path": str(hook), "sha256": installer.sha256_file(hook),
           "moved_user": True})
    # Old saves did not know the install root. One game is waiting for Steam to confirm removal.
    for appid, removing in ((1182900, None), (1091500, "")):
        settings = {"inject": removing is None, "inject_dir": str(Path(tree.common, "APlagueTaleRequiem/x64"))
                    if removing is None else ""}
        state.save_game(paths, {"appid": appid, "settings": settings, "options": {"removing": removing}})
        state.write_conf(paths, appid, settings, pkg, require_xmx=removing is None)
    return ctx, f, hook


def test_refresh_old_runtime_in_order_then_no_writes(older, tree, monkeypatch):
    ctx, f, hook = older
    paths = ctx.paths
    original = installer.install_wrapper
    unchanged = [f.dropin, f.path_unit, state.game_path(paths, 1182900), state.game_path(paths, 1091500),
                 os.path.join(tree.proton, shims.PROTON_IGDEXT)]
    before = snapshot(tree.home)
    events = []

    def publish_wrapper(src, dest):
        # The new CLI must actually run against the new lib at this point.
        result = subprocess.check_output([sys.executable, "-B", f.cli, "anticheat", tree.common])
        assert result.strip() == b"clear"
        assert Path(f.service_unit).read_text() == "old service\n" and "older plugin" in hook.read_text()
        with open(os.path.join(paths.base, ".lock")) as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        events.append("wrapper")
        return original(src, dest)

    def reload(cmd, **kw):
        with open(os.path.join(paths.base, ".lock")) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        events.append(cmd)
        return 0, ""

    monkeypatch.setattr(installer, "install_wrapper", publish_wrapper)
    changes = games.refresh_runtime(ctx, reload)
    assert changes == {"cli_and_lib": True, "wrapper": True, "units": 1, "hooks": 1, "confs": 1,
                       "pruned": []}
    assert events == ["wrapper", ["systemctl", "--user", "daemon-reload"]]
    assert Path(paths.wrapper).read_bytes() == Path(games.WRAPPER_SRC).read_bytes()
    assert os.access(paths.wrapper, os.X_OK) and "reshim 90" in Path(f.service_unit).read_text()
    assert hook.read_text() == installer.hook_text(paths.pkg_dir())
    action, = installer.Manifest(paths.manifest).actions
    assert action["sha256"] == installer.sha256_file(hook) and action["moved_user"]
    active = state.read_conf(state.conf_path(paths, 1182900))
    assert active["INSTALL_PATH"] == str(Path(tree.common, "APlagueTaleRequiem")) and active["REQUIRE_XMX"] == "1"
    assert state.load_game(paths, 1182900)["settings"]["install_path"] == active["INSTALL_PATH"]
    assert state.read_conf(state.conf_path(paths, 1091500))["REQUIRE_XMX"] == "0"
    after = snapshot(tree.home)
    assert all(before[Path(p)] == after[Path(p)] for p in unchanged)

    monkeypatch.setattr(installer, "install_wrapper", original)
    assert not any(games.refresh_runtime(ctx, reload).values())
    assert snapshot(tree.home) == after and len(events) == 2


def test_refresh_leaves_user_modified_hook_and_missing_files_alone(older):
    ctx, f, hook = older
    hook.write_text(hook.read_text() + "# user's edit\n")
    Path(f.service_unit).unlink()
    Path(state.conf_path(ctx.paths, 1091500)).unlink()
    before = snapshot(ctx.home)
    sd = Systemd()
    changes = games.refresh_runtime(ctx, sd)
    assert not changes["hooks"] and not changes["units"] and not sd.calls
    assert snapshot(ctx.home)[hook] == before[hook]
    assert not Path(f.service_unit).exists() and not Path(state.conf_path(ctx.paths, 1091500)).exists()


def test_global_off_refreshes_only_installed_game_runtime(older):
    ctx, f, hook = older
    globalmode.save_config(f, {"enabled": False})
    sd = Systemd()
    changes = games.refresh_runtime(ctx, sd)
    assert changes["wrapper"] and changes["cli_and_lib"] and changes["confs"] == 1
    assert "older plugin" in hook.read_text() and Path(f.service_unit).read_text() == "old service\n"
    assert not sd.calls


def test_startup_read_only_and_first_load_write_nothing(older, tmp_path, caplog):
    ctx, _, _ = older
    caplog.set_level(logging.INFO, logger="decky-test")
    state.save_plugin_settings(ctx.paths, {"read_only": True})
    before = snapshot(ctx.home)
    asyncio.run(load_plugin(ctx.home)._main())
    assert "refresh_runtime" in caplog.text and "read-only mode" in caplog.text
    assert snapshot(ctx.home) == before
    fresh = tmp_path / "fresh"
    asyncio.run(load_plugin(str(fresh))._main())
    assert not fresh.exists()


def test_failed_cli_update_leaves_old_wrapper_and_does_not_stop_loading(older, monkeypatch, caplog):
    ctx, _, _ = older
    p = load_plugin(ctx.home)
    main_thread = threading.get_ident()
    caplog.set_level(logging.INFO, logger="decky-test")

    def fail(*args):
        assert threading.get_ident() != main_thread
        raise installer.SetupError("private error")

    monkeypatch.setattr(globalmode, "install_cli", fail)
    asyncio.run(p._main())
    assert Path(ctx.paths.wrapper).read_text() == "# old wrapper\n"
    assert "decky-xess loaded" in caplog.text and "SetupError" in caplog.text
    assert "test_runtime.py" in caplog.text and "in fail" in caplog.text and "private error" not in caplog.text
