import os
from pathlib import Path

import pytest

from decky_xess import gamefiles, games, optiscaler, report, runs, state, steam, verify
from test_games import ctx
from test_installer import WRAPPER
from test_report import write_run


@pytest.mark.parametrize("appid,expects,problems", [
    (1091500, True, ["XMX is off.", "Proton needs XMX setup again."]),
    (1182900, False, []),
    (9000001, True, ["XMX is off.", "Proton needs XMX setup again."]),
    (264710, False, []),
])
def test_lifetime_answers_without_a_panel_report(ctx, appid, expects, problems, monkeypatch):
    game = steam.find_game(ctx.steam_root, appid)
    write_run(ctx.paths, appid, 1000)
    hook = Path(verify.hook_log_path(ctx.paths, appid))
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("hook ran\n")
    expected = verify.last_run(appid, game["compatdata"], ctx.paths, since=1001)
    journal = []
    ctx.journal = lambda start: journal.append(start) or ["diagnostic"]

    def unexpected(*args, **kwargs):
        pytest.fail("lifetime check requested panel diagnostics")

    with monkeypatch.context() as m:
        for module, name in ((report, "game_report"), (steam, "scan_games"), (optiscaler, "plan_for"),
                             (gamefiles, "scan")):
            m.setattr(module, name, unexpected)
        assert runs.launch_check(ctx, appid, "") == {"appid": appid, "name": game["name"], "expects": expects,
                                                     "problems": problems}
        m.setattr(gamefiles, "native_xess", unexpected)
        result = runs.run_result(ctx, appid, 1001)
    assert result == dict(expected, appid=appid, name=game["name"], install_path=game["install_path"], expects=expects,
                          used=False, fallback=None, optiscaler=optiscaler.log_summary(None), first_after_change=True,
                          time=result["time"], settings_updated=None)
    assert report.game_report(ctx, appid, "")["last_run"] == result
    assert journal == []
    details = report.game_report(ctx, appid, "", choice={"details": True})
    assert details["last_run"] == dict(result, journal=["diagnostic"])
    assert journal == [1000]


def test_missing_game_has_no_run_result(ctx):
    assert runs.launch_check(ctx, 77, "") == {"appid": 77, "expects": False, "problems": []}
    assert runs.run_result(ctx, 77, 123) == {"appid": 77, "expects": False, "first_after_change": False}


def test_native_evidence_expires_when_install_changes(ctx, tree):
    root = Path(tree.common) / "APlagueTaleRequiem"
    assert not runs.launch_check(ctx, 1182900, "")["expects"]
    (root / "LIBXESS_DX11.DLL").touch()
    os.utime(root, (1000, 1000))
    assert runs.run_result(ctx, 1182900, 1)["expects"]


def test_nested_anticheat_changes_are_fresh_at_launch_and_write(ctx, tree):
    appid = 1091500
    root = Path(tree.common) / "Cyberpunk 2077"
    opts = ctx.paths.wrapper + " %command%"
    settings = dict(state.DEFAULT_SETTINGS, fsr_xess=True, fg=2)
    state.save_game(ctx.paths, {"appid": appid, "settings": settings})
    state.write_conf(ctx.paths, appid, settings, ctx.paths.pkg_dir())
    assert not report.game_report(ctx, appid, opts)["files"]["anticheat"]
    before = root.stat().st_mtime_ns
    (root / "bin/x64/BEClient.dll").touch()
    assert root.stat().st_mtime_ns == before
    assert runs.launch_check(ctx, appid, opts) == {"appid": appid, "name": "Cyberpunk 2077", "expects": True,
                                                   "refused": True, "problems": ["Game files may be protected."]}
    with pytest.raises(games.WriteRefused, match="BattlEye"):
        games.enable(ctx, appid, opts, {}, WRAPPER)


def test_overlay_retry_and_switching_off_do_not_scan(ctx, monkeypatch):
    monkeypatch.setattr(gamefiles, "scan", lambda *a, **kw: pytest.fail("unexpected game scan"))
    games.set_overlay(ctx, 1091500, "", True, WRAPPER)
    edited = games.retry_pending(ctx, 1091500, "-user")
    assert games.confirm(ctx, 1091500, edited["options"])["ok"]
    assert not games.set_frame_generation(ctx, 1091500, edited["options"], 0, WRAPPER)["changed"]
