import os
import shutil

import pytest

from decky_xess import cleanup, games, installer, report, state
from test_games import ctx
from test_installer import WRAPPER


def test_offline_and_unlisted_library(ctx, tree):
    games.set_overlay(ctx, 264710, "", True, WRAPPER)
    os.rename(tree.sdcard, tree.sdcard + "-ejected")
    vdf = os.path.join(tree.steam, "steamapps", "libraryfolders.vdf")
    for listed in (True, False):
        if not listed:
            os.unlink(vdf)
        assert report.game_report(ctx, 264710, "")["error"] == "library offline"
        assert cleanup.uninstalled_games(ctx) == []
        with pytest.raises(games.WriteRefused, match="library offline"):
            cleanup.forget_uninstalled(ctx, 264710, True, "", "")
    assert os.path.isfile(state.game_path(ctx.paths, 264710))
    # A legacy record with no evidence of the game's library cannot establish an uninstall either.
    state.save_game(ctx.paths, state.load_game(ctx.paths, 777))
    assert cleanup.uninstalled_games(ctx) == []
    with pytest.raises(games.WriteRefused, match="unknown"):
        cleanup.forget_uninstalled(ctx, 777)


def test_prefix_only_never_offered(ctx, tree):
    m = installer.Manifest(ctx.paths.manifest)
    for appid, sd in ((1, False), (2, True), (3, False)):
        cd = tree.compatdata(appid, sd)
        os.makedirs(cd)
        installer.note_generated(os.path.join(cd, "shim"), "global", m)
    shutil.rmtree(tree.compatdata(1))
    os.rename(tree.sdcard, tree.sdcard + "-ejected")
    assert cleanup.uninstalled_games(ctx) == []
    with pytest.raises(games.WriteRefused, match="no per-game record"):
        cleanup.forget_uninstalled(ctx, 3, False, "-keep", "proton_11")
    m = installer.Manifest(ctx.paths.manifest)
    assert [os.path.basename(os.path.dirname(a["path"])) for a in m.actions] == ["2", "3"]
    installer.undo(m)
    assert len(m.actions) == 1 and m.actions[0]["path"].startswith(tree.sdcard)


def test_forget_restores_only_our_changes_and_rechecks_install(ctx, tree):
    orig = "VK_DRIVER_FILES=%s %%command%% -keep" % ctx.system_icd
    on = games.enable(ctx, 1091500, orig, {}, WRAPPER)
    games.confirm(ctx, 1091500, on["options"])
    games.remember_compat(ctx, 1091500, "", "proton_experimental")
    mf = os.path.join(tree.steam, "steamapps", "appmanifest_1091500.acf")
    os.rename(mf, mf + ".old")
    current = on["options"] + " -windowed"
    edits = cleanup.forget_uninstalled(ctx, 1091500, False, current, "proton_experimental")
    assert edits["options_reset"] == orig + " -windowed" and edits["compat_reset"] == ""
    edits = cleanup.forget_uninstalled(ctx, 1091500, False, current, "GE-Proton")
    assert edits["compat_reset"] is None and not edits["done"]
    os.rename(mf + ".old", mf)
    with pytest.raises(games.WriteRefused, match="installed"):
        cleanup.forget_uninstalled(ctx, 1091500, True, edits["options_reset"], "GE-Proton")
    assert os.path.isdir(os.path.join(tree.common, "Cyberpunk 2077"))


@pytest.mark.parametrize("kind", ["link", "shared"])
def test_folder_ownership_checked_again_before_cleanup(ctx, tree, kind):
    games.remember_compat(ctx, 1091500, "proton_11", "proton_experimental")
    mf = os.path.join(tree.steam, "steamapps", "appmanifest_1091500.acf")
    os.unlink(mf)
    assert cleanup.uninstalled_games(ctx)[0]["appid"] == 1091500
    folder = os.path.join(tree.common, "Cyberpunk 2077")
    if kind == "link":
        os.rename(folder, folder + ".old")
        os.symlink(folder + ".old", folder)
    else:
        with open(mf.replace("1091500", "777"), "w") as f:
            f.write('"AppState" { "appid" "777" "installdir" "Cyberpunk 2077" }')
    with pytest.raises(games.WriteRefused, match="link|another installed app"):
        cleanup.forget_uninstalled(ctx, 1091500, True, "", "proton_11")
    assert os.path.isdir(folder) and state.load_game(ctx.paths, 1091500)["compat"]


def test_compat_only_does_not_edit_options(ctx, tree):
    games.remember_compat(ctx, 1091500, "proton_11", "proton_experimental")
    os.unlink(os.path.join(tree.steam, "steamapps", "appmanifest_1091500.acf"))
    out = cleanup.forget_uninstalled(ctx, 1091500, False, "-keep", "GE-Proton")
    assert out["done"] and out["options_reset"] is None and out["compat_reset"] is None
