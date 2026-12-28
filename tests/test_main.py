"""main.py as Decky runs it (api_version 1: an instance of Plugin, positional arguments), with a stand-in for
Decky's own decky module."""

import asyncio
import importlib.util
import json
import logging
import os
import sys
import time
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


def test_run_calls(tree):
    """Steam's start and exit: the start record, then the result of exactly that run, as plain data."""
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        p.ctx.kernel_log = lambda start, end: []
        since = time.time() - 100
        check = await p.launch_check(1091500, None, since)
        unread = await p.game_report(1091500, None, True)
        result = await p.run_result(1091500, since, since + 60)
        return check, unread, result

    check, unread, result = asyncio.run(go())
    assert check["appid"] == 1091500 and "problems" in check
    assert unread["driver_state"]["unread"] and unread["checklist"][0]["text"] == \
        "Steam didn't return the launch options."
    assert unread["running_since"] is not None and unread["checklist"][4]["state"] == "pending"
    assert result["bound"] and result["gpu_check"] == "clear" and result["end"] is not None
    assert "offer_main" in result and "notice" in result
    json.dumps(result)
    assert not p.ctx.watches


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


def test_last_played_survives_reload_and_respects_read_only(tree):
    async def go():
        plugin = load_plugin(tree.home)
        await plugin._main()
        assert await plugin.set_last_played(1091500) == {}
        await plugin.set_read_only(True)
        assert await plugin.set_last_played(1593500) == {}   # skipped quietly, like a run result in read-only mode
        reloaded = load_plugin(tree.home)
        await reloaded._main()
        assert await reloaded.get_plugin_settings() == {"read_only": True, "last_played": 1091500}
        await reloaded.set_read_only(False)
        for invalid in (True, 0, -1, 2**32, "1593500", 1593500.0, None):
            assert "error" in await reloaded.set_last_played(invalid)
        assert (await reloaded.get_plugin_settings())["last_played"] == 1091500
        await reloaded.set_last_played(1593500)
        assert (await reloaded.get_plugin_settings())["last_played"] == 1593500

    asyncio.run(go())


def test_a_damaged_last_played_value_is_ignored(tree):
    from decky_xess import package, state
    paths = package.Paths(tree.home)
    for bad in (True, "1091500", 1091500.0, 0, -5, 2**32, None, [1091500]):
        os.makedirs(paths.base, exist_ok=True)
        with open(paths.settings, "w", encoding="utf-8") as f:
            json.dump({"read_only": True, "last_played": bad}, f)
        assert state.load_plugin_settings(paths) == {"read_only": True}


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
        assert (await p.game_report(1091500, ""))["pending_options"] == {"kind": "off", "expected": "",
                                                                         "owner": "wrapper"}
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


def test_installed_calls(tree):
    """Installed's calls as Decky makes them: positional, null for an absent value, plain data or an error."""
    p = load_plugin(tree.home)

    async def go():
        await p._main()
        await p.set_read_only(False)
        everything = await p.installed_overview(None, None, None)
        game = await p.installed_overview(1091500, None, "proton_experimental")
        bad = await p.installed_overview("1091500", None, None)
        unknown = await p.repair_component("everything")
        unit = await p.remove_component("igc")
        proton = await p.repair_proton(1091500, "", "proton_experimental", True)
        only = await p.remove_everything_plan(None, 1091500)
        other = await p.remove_everything_plan({"1182900": {"options": ""}}, 1091500)
        finish = await p.remove_everything_finish({}, 1091500)
        return everything, game, bad, unknown, unit, proton, only, other, finish

    everything, game, bad, unknown, unit, proton, only, other, finish = asyncio.run(go())
    json.dumps([everything, game])
    assert [c["id"] for c in everything["components"]] == ["package", "igc", "sdk", "optiscaler", "optipatcher",
                                                           "bridge", "ffx"]
    assert everything["game"] is None and game["game"]["appid"] == 1091500
    assert game["game"]["options"]["state"] == "unreadable" and game["game"]["proton"]["now"] == "Proton Experimental"
    assert "error" in bad and "error" in unknown and "error" in unit
    assert proton == {"error": "close the game first"}
    assert only == {"error": "No changes to remove for this game"}
    assert "Only this game" in other["error"]
    assert finish == {"error": "No changes to remove for this game"}
