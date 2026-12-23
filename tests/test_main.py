"""main.py as Decky runs it (api_version 1: an instance of Plugin, positional arguments), with a stand-in for
Decky's own decky module."""

import asyncio
import importlib.util
import logging
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_plugin(home):
    fake = types.ModuleType("decky")
    fake.DECKY_USER_HOME = home
    fake.DECKY_PLUGIN_DIR = ROOT
    fake.logger = logging.getLogger("decky-test")
    sys.modules["decky"] = fake
    spec = importlib.util.spec_from_file_location("decky_xess_main", os.path.join(ROOT, "main.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Plugin()


def test_panel_calls(tree):
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        games = await p.list_games()
        rep = await p.game_report(1091500, "%command%", False)
        bad = await p.game_report("not a number", "", False)
        s0 = await p.get_plugin_settings()
        s1 = await p.set_read_only(True)
        refused = await p.enable_game(1091500, "", {}, False)
        s2 = await p.set_read_only(False)
        no_pkg = await p.enable_game(1091500, "", {}, False)
        return games, rep, bad, s0, s1, s2, refused, no_pkg

    games, rep, bad, s0, s1, s2, refused, no_pkg = asyncio.run(go())
    assert [g["name"] for g in games][:2] == ["A Plague Tale: Requiem", "Cyberpunk 2077"]
    assert rep["found"] and rep["name"] == "Cyberpunk 2077"
    assert "error" in bad
    assert s0 == {"read_only": False} and s1 == {"read_only": True} and s2 == {"read_only": False}
    assert "read-only" in refused["error"]
    assert "error" in no_pkg   # no Intel GPU in the test tree (sysfs), no package: refused, nothing written


def test_executor_progress_reaches_decky_on_the_plugin_loop(tree, monkeypatch):
    from decky_xess import games
    p = load_plugin(tree.home)
    events = []

    async def emit(name, data):
        assert asyncio.get_running_loop() == p.loop
        events.append((name, data))

    def setup(ctx, progress):
        progress("OptiScaler", 10, 25)
        progress("Unpacking OptiScaler")
        return {}

    async def go():
        await p._main()
        sys.modules["decky"].emit = emit
        monkeypatch.setattr(games, "setup_tools", setup)
        assert await p.setup_tools() == {}
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(go())
    assert events == [("progress", {"op": "setup_tools", "stage": stage, "done": done, "total": total})
                      for stage, done, total in [("OptiScaler", 10, 25), ("Unpacking OptiScaler", 0, 0), ("", 0, 0)]]


def test_logs_omit_options_readbacks_and_exception_text(tree, caplog):
    p = load_plugin(tree.home)
    caplog.set_level(logging.INFO, logger="decky-test")

    def fail():
        raise OSError("private-error")

    async def go():
        await p._main()
        result = await p.set_overlay(1091500, "TOKEN=private-option %command%", True)
        assert "private-option" in result["options"]
        mismatch = await p.confirm_options(1091500, "private-readback")
        assert not mismatch["ok"] and mismatch["read_back"] == "private-readback"
        assert "error" in await p.game_report("private-invalid-id", "")
        assert (await p._bg(fail))["error"] == "private-error"

    asyncio.run(go())
    assert "set_overlay 1091500: ok" in caplog.text and "confirm_options 1091500: mismatch" in caplog.text
    assert "refused (ValueError)" in caplog.text and "failed (OSError)" in caplog.text
    assert "test_main.py" in caplog.text and "in fail" in caplog.text
    assert "private-" not in caplog.text


def test_null_cannot_confirm_empty_options(tree):
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        on = await p.set_overlay(1091500, "", True)
        assert (await p.confirm_options(1091500, on["options"]))["ok"]
        off = await p.set_overlay(1091500, on["options"], False)
        assert off["options"] == ""
        assert "Steam did not answer" in (await p.confirm_options(1091500, None))["error"]
        assert (await p.game_report(1091500, ""))["pending_options"] == {"kind": "off", "expected": ""}
        assert (await p.retry_pending(1091500, ""))["changed"] is False
        assert (await p.game_report(1091500, ""))["pending_options"] is None

    asyncio.run(go())


def test_panel_cache_invalidated_by_writes_even_without_game_mtime_changes(tree, monkeypatch):
    from decky_xess import gamefiles
    p = load_plugin(tree.home)
    scans = []
    scan = gamefiles.scan

    def count(root, **kw):
        scans.append(root)
        return scan(root, **kw)

    monkeypatch.setattr(gamefiles, "scan", count)

    async def go():
        await p._main()
        first = await p.game_report(1091500, "")
        first["settings"]["overlay"] = True
        assert not (await p.game_report(1091500, ""))["settings"]["overlay"]
        assert len(scans) == 1
        await p.set_read_only(True)
        await p.game_report(1091500, "")
        assert len(scans) == 2
        await p.set_read_only(False)
        on = await p.set_overlay(1091500, "", True)
        pending = await p.game_report(1091500, on["options"])
        assert pending["pending_options"]["kind"] == "on"
        assert (await p.confirm_options(1091500, on["options"]))["ok"]
        for _ in range(2):
            confirmed = await p.game_report(1091500, on["options"])
            assert confirmed["settings"]["overlay"] and confirmed["pending_options"] is None
        assert len(scans) == 4

    asyncio.run(go())
