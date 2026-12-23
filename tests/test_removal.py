import json
import os
import subprocess
import sys

import pytest

from decky_xess import cleanup, games, globalmode, installer, runs, shims, state
from test_games import ctx
from test_globalmode import Systemd
from test_installer import WRAPPER
from test_optiscaler import plague, tools


def test_dependents_cover_only_the_last_source(ctx):
    for appid, settings in ((1091500, {"fg": 2, "fsr_xess": True}), (1182900, {"inject": True, "xmx": True}),
                            (264710, {"overlay": True}), (9000001, {"inject": True})):
        st = state.load_game(ctx.paths, appid)
        st["settings"].update(settings)
        state.save_game(ctx.paths, st)
    assert games.dependents(ctx, "global") == [
        {"appid": 1091500, "name": "Cyberpunk 2077", "needs": ["fg", "fsr_xess"]},
        {"appid": 9000001, "name": "Example Arena", "needs": ["inject"]},
    ]
    assert games.dependents(ctx, "xmx:1182900")[0]["needs"] == ["inject"]
    with pytest.raises(games.WriteRefused, match="A Plague Tale"):
        games.disable(ctx, 1182900, "")
    games.global_enable(ctx, {}, Systemd())
    assert games.dependents(ctx, "xmx:1182900") == []
    with pytest.raises(games.WriteRefused, match="Cyberpunk"):
        games.global_disable(ctx, Systemd())
    assert globalmode.load_config(globalmode.Files(ctx.paths))["enabled"]


def test_per_game_route_keeps_shims_after_global_off(ctx, tree):
    games.global_enable(ctx, {}, Systemd())
    on = games.enable(ctx, 1091500, "", {}, WRAPPER)
    games.confirm(ctx, 1091500, on["options"])
    assert games.global_disable(ctx, Systemd())["ok"]
    assert shims.proton_state(tree.proton)["igdext"] == "shim"
    assert shims.prefix_state(tree.compatdata(1091500))["shim"]
    assert not shims.prefix_state(tree.compatdata(1182900))["shim"]


def test_disable_inject_preserves_later_proton_choice(ctx):
    games.remember_compat(ctx, 1091500, "proton_11", "proton_experimental")
    assert "compat_restore" not in games.disable_inject(ctx, 1091500, "", current_tool="GE-Proton")
    assert state.load_game(ctx.paths, 1091500)["compat"]["previous"] == "proton_11"


def test_remove_with_offline_actions_keeps_the_runtime(ctx, tree):
    games.global_enable(ctx, {}, Systemd())
    os.rename(tree.sdcard, tree.sdcard + "-ejected")
    with pytest.raises(games.WriteRefused, match="library offline"):
        cleanup.remove_everything_plan(ctx)
    with pytest.raises(games.WriteRefused, match="library offline"):
        cleanup.remove_everything_finish(ctx, {}, Systemd())
    assert os.path.isfile(globalmode.Files(ctx.paths).cli)


def test_restart_uses_steam_not_environment_d(ctx):
    games.global_enable(ctx, {}, Systemd())
    env = os.path.join(ctx.home, ".config", "environment.d")
    os.makedirs(env)
    with open(os.path.join(env, "xmx.conf"), "w") as f:
        f.write("VK_LOADER_LAYERS_ENABLE=VK_LAYER_XESS_xmx\nVK_ADD_LAYER_PATH=" + ctx.paths.pkg_dir() + "/layer\n")
    status = games.global_status(ctx)
    assert status["restart_needed"] and not status["active"]


def test_removal_waits_for_every_readback_and_keeps_settings(ctx, tree, tmp_path):
    paths = tools(tree, tmp_path)
    f = globalmode.Files(paths)
    state.save_plugin_settings(paths, {"read_only": False})
    folder = plague(tree)
    games.global_enable(ctx, {}, Systemd())
    games.remember_compat(ctx, 1182900, "proton_11", "proton_experimental")
    on = games.enable_inject(ctx, 1182900, "-keep", {}, WRAPPER)
    games.confirm(ctx, 1182900, on["options"])
    games.remember_compat(ctx, 1091500, "", "proton_experimental")
    runs.run_result(ctx, 264710, 1.0)  # a result by itself needs no Steam write
    steps = cleanup.remove_everything_plan(ctx)["steps"]
    assert [s["step"] for s in steps] == ["game", "game", "global_off", "remove_package", "remove_tools"]
    assert not steps[0]["needs_options"] and steps[0]["needs_tool"]
    assert steps[1]["needs_options"] and steps[1]["needs_tool"]
    current = {"1091500": {"tool": "GE-Proton"},
               "1182900": {"options": on["options"] + " -new", "tool": "proton_experimental"}}
    steps = cleanup.remove_everything_plan(ctx, current)["steps"]
    assert steps[0]["compat_reset"] is None and steps[0]["options_reset"] is None
    assert steps[1]["options_reset"] == "-keep -new" and steps[1]["compat_reset"] == "proton_11"
    confirmed = {"1091500": dict(current["1091500"], updated=steps[0]["updated"])}
    sd = Systemd()
    for read in (None, {"options": None, "tool": "proton_11"}, current["1182900"],
                 {"options": "-keep -new", "tool": "proton_experimental"}):
        if read:
            confirmed["1182900"] = dict(read, updated=steps[1]["updated"])
        failed = cleanup.remove_everything_finish(ctx, confirmed, sd)
        assert failed["left"] == [1182900] and failed["error"] and not sd.calls
        assert os.path.isfile(paths.wrapper) and os.path.exists(f.dropin) and os.path.isdir(paths.pkg_root)
    confirmed["1182900"] = {"updated": steps[1]["updated"], "options": "-keep -new", "tool": "proton_11"}
    done = cleanup.remove_everything_finish(ctx, confirmed, sd)
    assert done["ok"] and done["restart_needed"] and done["global_change"]["ok"] and not done["left"]
    assert os.path.isfile(paths.settings) and not state.game_ids(paths)
    for p in (paths.wrapper, paths.pkg_root, f.lib, f.cli, f.dropin, f.service_unit, f.path_unit, paths.downloads,
              os.path.join(paths.base, "tools"), os.path.join(folder, "x64", "dxgi.dll")):
        assert not os.path.exists(p)
    assert shims.proton_state(tree.proton)["igdext"] == "stock" and not installer.Manifest(paths.manifest).actions


def test_removal_rejects_a_newer_change_and_failed_unit(ctx):
    games.global_enable(ctx, {}, Systemd())
    games.set_overlay(ctx, 1091500, "", True, WRAPPER)
    first = cleanup.remove_everything_plan(ctx)["steps"][0]
    games.remember_compat(ctx, 1091500, "proton_11", "proton_experimental")
    confirmed = {"1091500": {"updated": first["updated"], "options": "", "tool": "proton_11"}}
    assert cleanup.remove_everything_finish(ctx, confirmed, Systemd())["left"] == [1091500]
    confirmed["1091500"]["updated"] = cleanup.remove_everything_plan(ctx)["steps"][0]["updated"]
    result = cleanup.remove_everything_finish(ctx, confirmed, lambda *a, **kw: (1, "stop failed"))
    assert not result["ok"] and "stop failed" in result["error"] and os.path.isfile(ctx.paths.wrapper)


def test_publish_failure_restores_previous_lib(ctx, monkeypatch):
    f = globalmode.Files(ctx.paths)
    globalmode.install_cli(f, games.PY_MODULES)
    dest = os.path.join(f.lib, "decky_xess")
    marker = os.path.join(dest, "old-version")
    open(marker, "w").close()
    replace = os.replace

    def fail(src, dst):
        if src == dest + ".new":
            assert os.path.exists(dest + ".old/old-version")
            raise OSError("rename failed")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="rename failed"):
        globalmode.install_cli(f, games.PY_MODULES)
    assert os.path.isfile(marker)
    monkeypatch.setattr(os, "replace", replace)
    globalmode.install_cli(f, games.PY_MODULES)
    assert not os.path.exists(marker) and not os.path.exists(dest + ".old") and not os.path.exists(dest + ".new")


def test_cli_lists_wrapper_games_without_options(ctx, tree):
    games.enable(ctx, 1091500, "-private", {}, WRAPPER)
    d = os.path.join(tree.steam, "userdata", "1", "config")
    os.makedirs(d)
    with open(os.path.join(d, "localconfig.vdf"), "w") as f:
        f.write('"UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" { '
                '"264710" { "LaunchOptions" "decky-xess-run %command% -private" } '
                '"1182900" { "LaunchOptions" "-other" } } } } } }')
    data = subprocess.check_output([sys.executable, globalmode.Files(ctx.paths).cli, "status", "--games"],
                                   env=dict(os.environ, HOME=tree.home))
    games_list = json.loads(data)
    assert [g["appid"] for g in games_list] == [264710, 1091500]
    assert games_list[0]["source"] == "Steam" and b"private" not in data
