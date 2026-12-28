import json
import os
import time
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
    notice, offer = result.pop("notice"), result.pop("offer_main")
    assert offer is False
    assert notice == ({"title": "XMX not confirmed", "body": "Open XeSS to check this run.", "critical": False}
                      if expects else None)
    # no injection: no OptiScaler log to tell whether XeSS was used (None, not False); no start record, no exit time
    assert result == dict(expected, appid=appid, name=game["name"], install_path=game["install_path"], expects=expects,
                          used=None, fallback=None, optiscaler=optiscaler.log_summary(None), first_after_change=True,
                          time=result["time"], settings_updated=None, bound=False, setup=None)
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


# --- one run: its start, its processes, its GPU resets, its result ------------------------------------------------

from test_kernel import RESET, TIMEOUT, GHOSTRUNNER, GHOST_RESET, line  # noqa: E402


def game_process(ctx, game, pid=129941, exe="AloneInTheDark-Win64-Shipping.exe", comm="AloneInTheDark-"):
    """The game as Wine runs it: the Windows path of its executable in argv[0]."""
    d = Path(ctx.proc) / str(pid)
    d.mkdir(parents=True)
    path = "Z:" + game["install_path"].replace("/", "\\") + "\\Binaries\\Win64\\" + exe
    (d / "cmdline").write_bytes(path.encode() + b"\0")
    (d / "comm").write_text(comm + "\n")


def hung(start):
    """The kernel's lines of 2026-12-28, at 3 minutes into the run."""
    t = start + 193.5
    return [line(t, RESET), line(t + 0.001, TIMEOUT)]


def mesa_main(tree):
    return tree.icd("intel_icd.x86_64.json", "home/mesa-main-c3d4571/lib64/libvulkan_intel.so",
                    "Mesa 27.0.0-devel (git-c3d4571baa)", where="home/mesa-main-c3d4571/share/vulkan/icd.d")


def test_use_mesa_main_after_a_hang(ctx, tree):
    """Alone in the Dark hung the GPU on System 26.3.2; Mesa main fixed it (2026-12-28)."""
    appid = 1091500
    mesa_main(tree)
    game = steam.find_game(ctx.steam_root, appid)
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    start = time.time() - 300
    runs.launch_check(ctx, appid, "", start)
    game_process(ctx, game)
    ctx.watches[appid].scan()
    ctx.kernel_log = lambda s, e: hung(start)
    r = runs.run_result(ctx, appid, start, start + 250)
    assert r["driver"] == {"id": "system", "mesa": "26.3.2"} and r["offer_main"] is True
    assert r["notice"] == {"title": "GPU hang at {hangTime} · Mesa 26.3.2", "body": "Try Mesa main for this game.",
                           "critical": True}
    rep = report.game_report(ctx, appid, "")
    assert rep["checklist"][4]["action"] == "use_main" and rep["card"]["primary"] == "run"
    assert rep["card"]["compact"] == "GPU hang {hangTime} · Mesa 26.3.2"
    # Use Mesa main: the game's own driver, confirmed by Steam
    edit = games.set_game_driver(ctx, appid, "main", "")
    games.confirm(ctx, appid, edit["options"])
    rep = report.game_report(ctx, appid, edit["options"])
    run = rep["checklist"][4]
    assert (run["state"], run["action"], run["detail"]) == ("fail", None, "Driver changed. Run again to check.")
    assert run["text"] == "The driver hung the GPU at {hangTime} (Mesa 26.3.2)."
    assert rep["checklist"][0]["text"] == "Mesa main 27.0-devel saved for next launch."


def test_a_run_from_start_to_result(ctx):
    appid = 1091500
    game = steam.find_game(ctx.steam_root, appid)
    start = time.time() - 300
    end = start + 250
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    runs.launch_check(ctx, appid, "", start)
    snap = report.start_snapshot(ctx, appid)
    assert snap["since"] == start and snap["pids"] == [] and snap["setup"]["inject"] is False
    assert snap["driver"]["id"] in ("system", "custom") and snap["planned_api"] is None
    assert json.loads(Path(verify.start_path(ctx.paths, appid)).read_text())["since"] == start
    # the game shows up in /proc a little later: the poll notes it (and keeps it on disk)
    game_process(ctx, game)
    assert ctx.watches[appid].scan() is True
    assert report.start_snapshot(ctx, appid)["pids"] == [129941]
    assert json.loads(Path(verify.start_path(ctx.paths, appid)).read_text())["comms"] == ["AloneInTheDark-"]
    # while it runs the panel shows this run, never the previous one as live
    rep = report.game_report(ctx, appid, "", running=True)
    assert rep["running_since"] == start and rep["checklist"][4]["text"] == "Game running. Results after exit."
    # exit: the kernel's lines for this PID are this run's hang
    reads = []
    ctx.kernel_log = lambda s, e: reads.append((s, e)) or hung(start)
    r = runs.run_result(ctx, appid, start, end)
    assert reads == [(start, end + 60)]
    assert r["gpu_check"] == "matched" and r["gpu_hang"]["time"] == pytest.approx(start + 193.501)
    assert len(r["gpu_hang"]["lines"]) == 2 and r["bound"] and r["driver"] == snap["driver"]
    assert (r["start"], r["end"]) == (start, end)
    assert r["notice"]["title"].startswith("GPU hang at {hangTime}") and r["notice"]["critical"]
    assert appid not in ctx.watches
    saved = verify.saved_result(ctx.paths, appid)
    assert saved["gpu_hang"]["lines"] and "notice" not in saved and "offer_main" not in saved
    # the panel: the lines only in Diagnostics
    rep = report.game_report(ctx, appid, "")
    assert rep["running_since"] is None and rep["last_run"]["gpu_hang"]["lines"] == []
    assert rep["checklist"][4] == {"id": "run", "state": "fail", "detail": None, "action": "drivers",
                                   "text": "The driver hung the GPU at {hangTime} (Mesa 26.3.2)."}
    assert r["offer_main"] is False and r["notice"]["body"] == "Open XeSS to check the driver."
    details = report.game_report(ctx, appid, "", choice={"details": True})
    assert details["last_run"]["gpu_hang"]["lines"] == hung(start)


def test_kernel_evidence_of_another_game_or_none(ctx):
    appid = 1091500
    game = steam.find_game(ctx.steam_root, appid)
    start = time.time() - 300
    runs.launch_check(ctx, appid, "", start)
    game_process(ctx, game)
    ctx.watches[appid].scan()
    t = start + 100
    ctx.kernel_log = lambda s, e: [line(t, GHOST_RESET), line(t, GHOSTRUNNER)]
    r = runs.run_result(ctx, appid, start, start + 200)
    assert (r["gpu_check"], r["gpu_hang"], r["offer_main"]) == ("clear", None, False)
    ctx.kernel_log = lambda s, e: None
    assert runs.run_result(ctx, appid, start, start + 200)["gpu_check"] == "unavailable"
    # no exit time: not checked
    assert runs.run_result(ctx, appid, start)["gpu_check"] == "not_checked"


def test_comm_when_the_game_was_not_seen(ctx, tree):
    """Without its processes, the selected executable's name, cut to 15 characters, links the reset."""
    appid = 1182900
    start = time.time() - 300
    st = state.load_game(ctx.paths, appid)
    st["settings"].update(inject=True, inject_exe="AloneInTheDark-Win64-Shipping.exe")
    state.save_game(ctx.paths, st)
    runs.launch_check(ctx, appid, "", start)
    ctx.kernel_log = lambda s, e: hung(start)
    r = runs.run_result(ctx, appid, start, start + 250)
    assert r["gpu_check"] == "matched"


def test_a_late_result_never_replaces_a_newer_run(ctx):
    appid = 1091500
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    first, second = time.time() - 600, time.time() - 100
    runs.launch_check(ctx, appid, "", first)
    runs.launch_check(ctx, appid, "", second)       # Steam started it again before the first answer
    newer = runs.run_result(ctx, appid, second, second + 50)
    assert newer["bound"] and verify.saved_result(ctx.paths, appid)["start"] == pytest.approx(second, abs=1)
    late = runs.run_result(ctx, appid, first, first + 50)
    # the late answer: no start of its own (the record is the newer run's), and kept out of the file
    assert late["stale"] and not late["bound"] and late["driver"] is None
    assert verify.saved_result(ctx.paths, appid)["start"] == pytest.approx(second, abs=1)


def test_read_only_keeps_the_run_in_memory(ctx):
    appid = 1091500
    state.save_plugin_settings(ctx.paths, {"read_only": True})
    start = time.time() - 100
    runs.launch_check(ctx, appid, "", start)
    assert not os.path.exists(verify.start_path(ctx.paths, appid))
    assert report.start_snapshot(ctx, appid)["since"] == start
    r = runs.run_result(ctx, appid, start, start + 50)
    assert r["bound"] and not os.path.exists(verify.result_path(ctx.paths, appid))


def test_legacy_result_files_read_as_unknown(ctx):
    appid = 1091500
    old = {"appid": appid, "status": "fallback", "text": "OptiScaler used FSR 2.2, not XeSS", "time": 1798480995.0,
           "start": 1798480740.0, "used": False, "start_text": "2026-12-28 17:19:00",
           "fallback": {"name": "fsr22", "label": "FSR 2.2", "reason": "bridge"}}
    os.makedirs(ctx.paths.runs, exist_ok=True)
    Path(verify.result_path(ctx.paths, appid)).write_text(json.dumps(old))
    lr = verify.saved_result(ctx.paths, appid)
    assert lr == dict(old, end=None, driver=None, planned_api=None, api=None, gpu_check="not_checked",
                      gpu_hang=None)
    rep = report.game_report(ctx, appid, "")
    run = rep["checklist"][4]
    assert run["text"] == "OptiScaler used FSR 2.2, not XeSS." and rep["last_run"]["gpu_check"] == "not_checked"
    # a broken hang record is no hang
    Path(verify.result_path(ctx.paths, appid)).write_text(json.dumps(dict(old, gpu_check="matched", gpu_hang="x")))
    lr = verify.saved_result(ctx.paths, appid)
    assert (lr["gpu_check"], lr["gpu_hang"]) == ("not_checked", None)


def test_run_result_reads_journal_and_folder_outside_the_lock(ctx, monkeypatch):
    """The kernel's journal (up to 5 s) and the comm fallback's folder scan run without the state lock, so that the
    panel's writes don't wait; the record is compared and written under it."""
    from decky_xess import sysutil
    lock = os.path.join(ctx.paths.base, ".lock")
    seen = []

    def held():
        return bool((getattr(sysutil._held, "depth", None) or {}).get(lock))

    def journal(start, end):
        seen.append(("journal", held()))
        return ["%.6f host kernel: xe 0000:00:02.0: [drm] Timedout job: seqno=1, guc_id=4, flags=0x0 in "
                "Cyberpunk2077.e [4242]" % (start + 10)]
    ctx.kernel_log = journal
    scan = optiscaler.exe_candidates
    monkeypatch.setattr(optiscaler, "exe_candidates", lambda *a, **kw: seen.append(("scan", held())) or scan(*a, **kw))
    save = verify.save_result
    monkeypatch.setattr(verify, "save_result", lambda paths, r: seen.append(("save", held())) or save(paths, r))
    since = time.time() - 100
    result = runs.run_result(ctx, 1091500, since, since + 60)
    assert result["gpu_check"] == "clear"
    assert seen == [("journal", False), ("scan", False), ("save", True)]
