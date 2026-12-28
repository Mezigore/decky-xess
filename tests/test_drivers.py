"""The driver choices (system, stable, main), a game's driver in its launch options, the default for every game."""

import json
import os

import pytest

from conftest import elf_header
from decky_xess import cleanup, drivers, games, globalmode, installer, launchopts, report, state
from decky_xess.package import PACKAGE
from test_globalmode import Systemd
from test_installer import WRAPPER
from test_launchopts import CYBERPUNK, PLAGUE

MESA_MAIN = "Mesa 27.0.0-devel (git-c3d4571baa)"


@pytest.fixture
def d(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    radeon = tree.icd("radeon_icd.x86_64.json", "usr/lib64/libvulkan_radeon.so")
    main = tree.icd("intel_icd.x86_64.json", "home/mesa-main-c3d4571/lib64/libvulkan_intel.so", MESA_MAIN,
                    where="home/mesa-main-c3d4571/share/vulkan/icd.d")
    os_release = os.path.join(tree.root, "os-release")
    with open(os_release, "w") as f:
        f.write('NAME="Bazzite"\nVERSION_ID=43\n')
    proc = os.path.join(tree.root, "proc")
    os.makedirs(proc)
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0xb082"), system_icd=sysicd,
                         proc=proc, os_release=os_release)
    pkg = tree.package(ctx.paths.pkg_root, stable="Mesa 26.3.3")
    state.save_plugin_settings(ctx.paths, {"read_only": False})
    return {"ctx": ctx, "sysicd": sysicd, "radeon": radeon, "main": main, "pkg": pkg, "proc": proc,
            "stable": drivers.stable_icd(ctx.paths), "f": globalmode.Files(ctx.paths)}


def steam(d, env, pid="4242"):
    """A Steam process of this user with that environment (session.steam_environ reads /proc)."""
    p = os.path.join(d["proc"], pid)
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, "comm"), "w") as f:
        f.write("steam\n")
    with open(os.path.join(p, "environ"), "wb") as f:
        f.write(b"".join(("%s=%s" % kv).encode() + b"\0" for kv in env.items()))


def by_id(pick):
    return {o["id"]: o for o in pick["choices"]}


def david(d, text=PLAGUE):
    return text.replace("/home/david", d["ctx"].home)


# --- the three choices --------------------------------------------------------------------------------------------

def test_all_three_supported(d):
    pick = games.driver_choices(d["ctx"])
    assert [o["id"] for o in pick["choices"]] == ["system", "stable", "main"]
    o = by_id(pick)
    assert o["system"] == {"id": "system", "mesa": "26.3.2", "source": "Bazzite", "available": True, "xmx": True,
                           "reason": None}
    assert o["stable"] == {"id": "stable", "mesa": "26.3.3", "source": "xess-xmx-linux", "available": True,
                           "xmx": True, "reason": None}
    assert o["main"] == {"id": "main", "mesa": "27.0.0-devel", "source": "~/mesa-main-c3d4571", "available": True,
                         "xmx": True, "reason": None}
    # nothing saved yet: main proposed, not applied; Steam not running: the session's driver unknown
    assert pick["defaults"] == {"selected": "main", "saved": False, "active": None, "restart_needed": False}
    assert pick["game"] is None
    assert not os.path.exists(d["f"].config) and not os.path.exists(d["f"].dropin)


def test_missing_choices(d, tree):
    os.unlink(os.path.join(d["pkg"], "lib", "mesa-" + PACKAGE["stable"], "libvulkan_intel.so"))
    os.unlink(os.path.join(tree.home, "mesa-main-c3d4571", "lib64", "libvulkan_intel.so"))
    o = by_id(games.driver_choices(d["ctx"]))
    assert o["stable"] == {"id": "stable", "mesa": None, "source": "xess-xmx-linux", "available": False, "xmx": None,
                           "reason": "Not installed"}
    assert o["main"]["available"] is False and o["main"]["reason"] == "Driver library missing"
    os.rename(os.path.join(tree.home, "mesa-main-c3d4571"), os.path.join(tree.root, "elsewhere"))
    assert by_id(games.driver_choices(d["ctx"]))["main"]["reason"] == "Not installed"
    with pytest.raises(games.WriteRefused, match="Mesa main: Not installed"):
        games.set_default_driver(d["ctx"], "main", Systemd())
    with pytest.raises(games.WriteRefused, match="Stable: Not installed"):
        games.set_game_driver(d["ctx"], 1091500, "stable", "")


def test_stable_needs_the_pinned_release(d, tree):
    import shutil
    shutil.rmtree(d["pkg"])
    old = tree.package(d["ctx"].paths.pkg_root, top="xess-xmx-linux-20261219")
    lib = os.path.join(old, "lib", "mesa-stock-26.3.2", "libvulkan_intel.so")
    os.makedirs(os.path.dirname(lib))
    with open(lib, "wb") as f:
        f.write(elf_header() + b"\0Mesa 26.3.2\0")
    o = by_id(games.driver_choices(d["ctx"]))
    # the older release keeps working, but its 26.3.2 build is not offered as Stable 26.3.3
    assert o["stable"]["available"] is False
    assert o["stable"]["reason"] == "Not in xess-xmx-linux 20261219: update to 20261226"
    assert o["system"]["xmx"] is True and o["main"]["xmx"] is True


def test_unsupported_and_unknown(d, tree):
    tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 25.3.1")
    o = by_id(games.driver_choices(d["ctx"]))
    assert (o["system"]["xmx"], o["system"]["reason"]) == (False, "The layer doesn't support Mesa 25.3")
    with open(os.path.join(tree.home, "mesa-main-c3d4571", "lib64", "libvulkan_intel.so"), "wb") as f:
        f.write(elf_header(machine=183) + b"\0" + MESA_MAIN.encode() + b"\0")    # an aarch64 build
    assert by_id(games.driver_choices(d["ctx"]))["main"]["xmx"] is False
    assert by_id(games.driver_choices(d["ctx"]))["main"]["reason"] == "Not a 64-bit x86 driver"
    with open(os.path.join(tree.root, "usr", "lib64", "libvulkan_intel.so"), "wb") as f:
        f.write(elf_header() + b"\0no version here\0")
    assert by_id(games.driver_choices(d["ctx"]))["system"]["xmx"] is None
    assert by_id(games.driver_choices(d["ctx"]))["system"]["reason"] == "Couldn't read the Mesa version"


def test_unknown_without_package_and_no_gpu(d, tree):
    import shutil
    shutil.rmtree(d["pkg"])
    o = by_id(games.driver_choices(d["ctx"]))
    assert (o["system"]["xmx"], o["system"]["reason"]) == (None, "Unknown until xess-xmx-linux is set up")
    assert o["main"]["available"] and o["main"]["xmx"] is None
    assert (o["stable"]["available"], o["stable"]["xmx"]) == (False, None)
    tree.package(d["ctx"].paths.pkg_root, stable="Mesa 26.3.3")
    tree.sysfs("0x1234")
    assert by_id(games.driver_choices(d["ctx"]))["system"]["reason"] == "This GPU isn't in the layer's list"
    tree.sysfs("0x7480", vendor="0x1002")
    assert by_id(games.driver_choices(d["ctx"]))["main"] == dict(o["main"], xmx=False, reason="No Intel GPU found")


# --- a game's driver: what Steam has ------------------------------------------------------------------------------

def test_davids_hand_typed_main(d):
    ctx = d["ctx"]
    opts = david(d)
    assert opts.startswith("VK_DRIVER_FILES=%s intel_storage_cache_policy_wt=false " % d["main"])
    game = games.driver_choices(ctx, 1182900, opts)["game"]
    assert game == {"appid": 1182900, "selected": "main", "owner": "steam",
                    "effective": {"id": "main", "mesa": "27.0.0-devel"}, "blocked": None}
    rel = "mesa-main-c3d4571/share/vulkan/icd.d/intel_icd.x86_64.json"
    for form in ("~/" + rel, "$HOME/" + rel, '"${HOME}/%s"' % rel, "%s:%s" % (d["main"], d["radeon"]),
                 "%s:%s" % (d["radeon"], d["main"])):
        g = games.driver_choices(ctx, 1182900, "VK_ICD_FILENAMES=%s %%command%%" % form)["game"]
        assert (g["selected"], g["owner"], g["blocked"]) == ("main", "steam", None), form
    # an ICD of its own for the same library is the same driver
    other = os.path.join(ctx.home, "my_icd.json")
    with open(other, "w") as f:
        json.dump({"ICD": {"library_path": os.path.join(ctx.home, "mesa-main-c3d4571", "lib64",
                                                        "libvulkan_intel.so"), "library_arch": "64"}}, f)
    g = games.driver_choices(ctx, 1182900, "VK_DRIVER_FILES=%s %%command%%" % other)["game"]
    assert g["selected"] == "main"


def test_unclear_and_inherited(d, tree):
    ctx = d["ctx"]

    def game(opts):
        return games.driver_choices(ctx, 1182900, opts)["game"]
    assert game("") == {"appid": 1182900, "selected": "default", "owner": "inherited", "effective": None,
                        "blocked": None}
    assert game(None)["selected"] is None and game(None)["owner"] == "unknown"
    assert game(None)["blocked"] == "Steam didn't return the launch options."
    for opts, why in (("VK_DRIVER_FILES=%s VK_ICD_FILENAMES=%s %%command%%" % (d["main"], d["sysicd"]), "More than one"),
                      ("VK_DRIVER_FILES='%s %%command%%" % d["main"], "can't be read"),
                      ("VK_DRIVER_FILES=$MY_DIR/icd.json %command%", "Can't resolve"),
                      ("VK_DRIVER_FILES=%s:%s %%command%%" % (d["main"], d["sysicd"]), "More than one Intel"),
                      ("VK_DRIVER_FILES=%s true ; %%command%%" % d["main"], "Several commands"),
                      ("VK_DRIVER_FILES=%s -novid" % d["main"], "without %command%")):
        g = game(opts)
        assert g["selected"] is None and g["owner"] == "unknown" and why in g["blocked"], opts
        with pytest.raises(games.WriteRefused):
            games.set_game_driver(ctx, 1182900, "stable", opts, True)
    other = tree.icd("intel_icd.x86_64.json", "opt/mesa/libvulkan_intel.so", "Mesa 26.0.1", where="opt/icd")
    g = game("VK_DRIVER_FILES=%s %%command%%" % other)
    assert (g["selected"], g["owner"], g["effective"]) == ("custom", "steam", {"id": "custom", "mesa": "26.0.1"})
    # xess-xmx-linux's own wrapper with both variables (David's Cyberpunk): recognised, not rewritten
    g = game(david(d, CYBERPUNK))
    assert (g["selected"], g["owner"]) == ("main", "steam") and "XMX_STOCK_ICD" in g["blocked"]
    with pytest.raises(games.WriteRefused, match="XMX_STOCK_ICD"):
        games.set_game_driver(ctx, 1091500, "stable", david(d, CYBERPUNK), True)


# --- a game's driver: the plugin's edit ---------------------------------------------------------------------------

def test_replace_manual_keeps_other_variables(d):
    ctx = d["ctx"]
    opts = david(d)
    with pytest.raises(games.WriteRefused, match="set in Steam"):
        games.set_game_driver(ctx, 1182900, "stable", opts)
    assert state.load_game(ctx.paths, 1182900)["driver"] is None
    with pytest.raises(games.WriteRefused, match="Close the game"):
        games.set_game_driver(ctx, 1182900, "stable", opts, True, True)
    assert games.set_game_driver(ctx, 1182900, "main", opts) == {"options": opts, "changed": False}   # the same
    res = games.set_game_driver(ctx, 1182900, "stable", opts, True)
    assert res == {"options": opts.replace("VK_DRIVER_FILES=" + d["main"], "VK_DRIVER_FILES=" + d["stable"]),
                   "changed": True}
    assert launchopts.WRAPPER_NAME not in res["options"] and json.load(open(d["stable"]))["ICD"]["library_path"] \
        == os.path.join(d["pkg"], "lib", "mesa-stock-26.3.3", "libvulkan_intel.so")
    rep = report.game_report(ctx, 1182900, res["options"])
    assert rep["pending_options"] == {"kind": "on", "expected": res["options"], "owner": "driver"}
    assert games.confirm(ctx, 1182900, opts)["ok"] is False
    assert games.confirm(ctx, 1182900, res["options"])["ok"] is True
    g = games.driver_choices(ctx, 1182900, res["options"])["game"]
    assert (g["selected"], g["owner"], g["effective"]) == ("stable", "plugin", {"id": "stable", "mesa": "26.3.3"})
    # Remove everything puts the hand-written main back, exactly
    plan = cleanup.remove_everything_plan(ctx, {"1182900": {"options": res["options"], "tool": ""}})
    assert plan["steps"][0]["options_reset"] == opts
    later = res["options"] + " -windowed"
    plan = cleanup.remove_everything_plan(ctx, {"1182900": {"options": later, "tool": ""}})
    assert plan["steps"][0]["options_reset"] == opts + " -windowed"
    # Use default: the plugin's own choice comes out without asking; the hand-written one is not brought back
    back = games.set_game_driver(ctx, 1182900, "default", res["options"])
    assert back["options"] == opts.replace("VK_DRIVER_FILES=%s " % d["main"], "")
    assert games.confirm(ctx, 1182900, back["options"])["ok"]
    assert state.load_game(ctx.paths, 1182900)["driver"] is None


def test_remove_manual_needs_consent(d):
    ctx = d["ctx"]
    opts = "VK_DRIVER_FILES=%s %%command%% -dx12" % d["main"]
    with pytest.raises(games.WriteRefused, match="set in Steam"):
        games.set_game_driver(ctx, 1091500, "default", opts)
    res = games.set_game_driver(ctx, 1091500, "default", opts, True)
    assert res == {"options": "%command% -dx12", "changed": True}
    assert report.game_report(ctx, 1091500, opts)["pending_options"]["owner"] == "driver"
    with pytest.raises(games.WriteRefused, match="set in Steam"):    # Steam had another edit meanwhile: ask again
        games.retry_pending(ctx, 1091500, opts + " -windowed")
    assert state.load_game(ctx.paths, 1091500)["driver"]["removing"] == "%command% -dx12"
    assert games.retry_pending(ctx, 1091500, opts) == {"changed": True, "options": "%command% -dx12"}
    assert games.confirm(ctx, 1091500, "%command% -dx12")["ok"] and state.load_game(ctx.paths, 1091500)["driver"] is None


def test_retry_keeps_consent_only_for_the_same_input(d):
    ctx = d["ctx"]
    opts = "VK_DRIVER_FILES=%s %%command%%" % d["main"]
    res = games.set_game_driver(ctx, 1091500, "system", opts, True)
    assert res["options"] == "VK_DRIVER_FILES=%s %%command%%" % d["sysicd"]
    again = games.retry_pending(ctx, 1091500, opts)                    # Steam did not take it: same input
    assert again == {"changed": True, "options": res["options"]}
    with pytest.raises(games.WriteRefused, match="set in Steam"):
        games.retry_pending(ctx, 1091500, opts + " -dx12")              # a new hand edit: ask again
    assert state.load_game(ctx.paths, 1091500)["driver"]["pending"] == res["options"]
    assert games.retry_pending(ctx, 1091500, res["options"])["changed"] is False
    assert state.load_game(ctx.paths, 1091500)["driver"]["applied"] == res["options"]


def test_pin_alone_then_with_the_wrapper(d):
    ctx = d["ctx"]
    res = games.set_game_driver(ctx, 1091500, "main", "")
    assert res == {"options": "VK_DRIVER_FILES=%s %%command%%" % d["main"], "changed": True}
    assert not os.path.exists(ctx.paths.wrapper) and not os.path.exists(state.conf_path(ctx.paths, 1091500))
    games.confirm(ctx, 1091500, res["options"])
    assert games.enabled_games(ctx) == []                                # the package is not needed for main
    on = games.set_overlay(ctx, 1091500, res["options"], True, WRAPPER)
    assert on["options"] == "VK_DRIVER_FILES=%s %s %%command%%" % (d["main"], ctx.paths.wrapper)
    games.confirm(ctx, 1091500, on["options"])
    change = games.set_game_driver(ctx, 1091500, "stable", on["options"])   # the plugin's own: no consent needed
    assert change["options"] == "VK_DRIVER_FILES=%s %s %%command%%" % (d["stable"], ctx.paths.wrapper)
    with pytest.raises(games.WriteRefused, match="not confirmed"):
        games.set_game_driver(ctx, 1091500, "main", change["options"])
    games.confirm(ctx, 1091500, change["options"])
    assert games.enabled_games(ctx) == [1091500]
    off = games.set_overlay(ctx, 1091500, change["options"], False, WRAPPER)
    assert off["options"] == "VK_DRIVER_FILES=%s %%command%%" % d["stable"]    # the driver stays
    games.confirm(ctx, 1091500, off["options"])
    back = games.set_game_driver(ctx, 1091500, "default", off["options"])
    assert back == {"options": "", "changed": True}                      # %command% was the plugin's too
    games.confirm(ctx, 1091500, "")
    assert state.load_game(ctx.paths, 1091500)["driver"] is None


def test_pin_without_command_and_exact_undo(d):
    ctx = d["ctx"]
    res = games.set_game_driver(ctx, 1091500, "system", "-novid -dx12")
    assert res["options"] == "VK_DRIVER_FILES=%s %%command%% -novid -dx12" % d["sysicd"]
    games.confirm(ctx, 1091500, res["options"])
    plan = cleanup.remove_everything_plan(ctx, {"1091500": {"options": res["options"], "tool": ""}})
    assert plan["steps"][0]["options_reset"] == "-novid -dx12"
    plan = cleanup.remove_everything_plan(ctx, {"1091500": {"options": res["options"] + " -x", "tool": ""}})
    assert plan["steps"][0]["options_reset"] == "-novid -dx12 -x"


def test_quoting_and_other_gpus_kept(d):
    ctx = d["ctx"]
    opts = 'A="x y" VK_DRIVER_FILES="$HOME/mesa-main-c3d4571/share/vulkan/icd.d/intel_icd.x86_64.json:%s" ' \
           'gamemoderun %%command%% "-arg with space"' % d["radeon"]
    res = games.set_game_driver(ctx, 1091500, "system", opts, True)
    assert res["options"] == 'A="x y" VK_DRIVER_FILES="%s:%s" gamemoderun %%command%% "-arg with space"' % (
        d["sysicd"], d["radeon"])
    opts = "VK_DRIVER_FILES=%s:~/x/radeon.json %%command%%" % d["main"]   # bare, ~ kept as written
    res = games.set_game_driver(ctx, 1182900, "system", opts, True)
    assert res["options"] == "VK_DRIVER_FILES=%s:~/x/radeon.json %%command%%" % d["sysicd"]


def test_per_game_xmx_stock_icd_follows(d, tree):
    ctx = d["ctx"]
    orig = "VK_DRIVER_FILES=%s %%command%% --launcher-skip" % d["main"]
    on = games.enable(ctx, 1091500, orig, {}, WRAPPER)
    assert on["options"] == "VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s %s %%command%% --launcher-skip" % (
        d["main"], d["main"], ctx.paths.wrapper)
    games.confirm(ctx, 1091500, on["options"])
    g = games.driver_choices(ctx, 1091500, on["options"])["game"]
    assert (g["selected"], g["owner"], g["blocked"]) == ("main", "steam", None)   # the plugin's XMX_STOCK_ICD
    res = games.set_game_driver(ctx, 1091500, "stable", on["options"], True)
    assert res["options"] == "VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s %s %%command%% --launcher-skip" % (
        d["stable"], d["stable"], ctx.paths.wrapper)
    games.confirm(ctx, 1091500, res["options"])
    assert "XMX_STOCK_ICD=" + d["stable"] in state.load_game(ctx.paths, 1091500)["options"]["added"]
    off = games.disable(ctx, 1091500, res["options"])                     # XMX off: the driver choice stays
    assert off["options"] == "VK_DRIVER_FILES=%s %%command%% --launcher-skip" % d["stable"]


# --- the default for every game ---------------------------------------------------------------------------------

def test_default_with_xmx_off_then_on(d, tree):
    ctx, f = d["ctx"], d["f"]
    sd = Systemd()
    res = games.set_default_driver(ctx, "main", sd)
    assert res["ok"] and res["restart_needed"] is True
    cfg = globalmode.load_config(f)
    assert cfg["driver"] == {"kind": "icd", "icd": d["main"]} and cfg["driver_saved"] and not cfg["enabled"]
    assert os.path.isfile(f.dropin) and not os.path.exists(f.path_unit)     # no Proton watcher without XMX
    env = open(f.session_env).read()
    assert "VK_DRIVER_FILES='%s" % d["main"] in env and globalmode.LAYER not in env
    assert "DECKY_XESS_SESSION='driver'" in env
    assert ["systemctl", "--user", "daemon-reload"] in [c[0] for c in sd.calls]
    vk = [c for c in sd.calls if c[0][0] == "vulkaninfo"][-1][1]
    assert vk["VK_DRIVER_FILES"].startswith(d["main"]) and "VK_LOADER_LAYERS_ENABLE" not in vk

    steam(d, {"HOME": tree.home})                                       # Game Mode before the restart
    dflt = games.driver_choices(ctx)["defaults"]
    assert dflt == {"selected": "main", "saved": True, "active": {"id": "system", "mesa": "26.3.2"},
                    "restart_needed": True}
    assert games.global_status(ctx)["defaults"] == dflt
    steam(d, globalmode.read_status(f)["vars"])                         # after it
    assert games.driver_choices(ctx)["defaults"]["active"] == {"id": "main", "mesa": "27.0.0-devel"}
    assert games.driver_choices(ctx)["defaults"]["restart_needed"] is False

    # XMX on keeps the saved driver; a new default while XMX is on: no off and on again
    games.global_enable(ctx, {}, runner=Systemd())
    assert globalmode.load_config(f)["driver"]["icd"] == d["main"]
    xmx_env = globalmode.read_status(f)["vars"]
    steam(d, xmx_env)
    assert games.global_status(ctx)["restart_needed"] is False
    res = games.set_default_driver(ctx, "stable", Systemd())
    assert res["ok"] and res["restart_needed"] is True and globalmode.load_config(f)["enabled"]
    st = games.global_status(ctx)
    assert st["driver_restart_needed"] and st["restart_needed"] and st["active"]
    assert "VK_DRIVER_FILES='%s" % d["stable"] in open(f.session_env).read()
    # a layer delta alone is not a driver delta
    steam(d, dict(globalmode.read_status(f)["vars"], VK_ADD_LAYER_PATH="/old/layer"))
    st = games.global_status(ctx)
    assert st["restart_needed"] and not st["driver_restart_needed"]

    # a default that fails the check: refused, the working one stays
    with pytest.raises(games.WriteRefused, match="would not work"):
        games.set_default_driver(ctx, "main", Systemd((1, "ERROR_INITIALIZATION_FAILED")))
    assert globalmode.load_config(f)["driver"] == {"kind": "stable", "icd": None}

    # XMX off again: the default stays, for a driver-only session
    off = games.global_disable(ctx, runner=Systemd())
    assert off["ok"] and os.path.isfile(f.dropin) and not os.path.exists(f.path_unit)
    assert globalmode.load_config(f)["driver_saved"]
    assert globalmode.read_status(f)["driver_only"] and globalmode.LAYER not in open(f.session_env).read()

    # Remove everything: the session's override goes too
    out = cleanup.remove_everything_finish(ctx, {}, Systemd())
    assert out["ok"] and not os.path.exists(f.dropin) and not os.path.exists(f.config)


def test_default_system_while_off_needs_no_session(d):
    ctx, f = d["ctx"], d["f"]
    games.set_default_driver(ctx, "main", Systemd())
    res = games.set_default_driver(ctx, "system", Systemd())
    assert res["ok"] and not os.path.exists(f.dropin)
    assert games.driver_choices(ctx)["defaults"]["selected"] == "system"
    assert games.driver_choices(ctx)["defaults"]["saved"] is True


def test_driver_only_check_falls_back(d):
    ctx, f = d["ctx"], d["f"]
    games.set_default_driver(ctx, "main", Systemd())
    os.unlink(d["main"])
    s = globalmode.run_check(f, d["sysicd"], ctx.sys_drm, Systemd())
    assert s["ok"] is False and "manifest missing" in s["reason"] and "=" not in open(f.session_env).read()
    # the check failed with this configuration: not a restart to wait for
    assert globalmode.driver_restart_needed(f, globalmode.load_config(f), {"HOME": "/x"}) is False


def test_legacy_config_and_proposal(d):
    ctx, f = d["ctx"], d["f"]
    with open(f.config, "w") as fh:
        json.dump({"enabled": True, "pkg": d["pkg"], "driver": {"kind": "system", "icd": None}}, fh)
    assert games.driver_choices(ctx)["defaults"]["selected"] == "main"       # maybe never chosen: main proposed
    assert games.driver_choices(ctx)["defaults"]["saved"] is False
    with open(f.config, "w") as fh:
        json.dump({"enabled": True, "pkg": d["pkg"], "driver": {"kind": "icd", "icd": d["main"]}}, fh)
    assert games.driver_choices(ctx)["defaults"] == dict(games.driver_choices(ctx)["defaults"], selected="main",
                                                         saved=True)
    with open(f.config, "w") as fh:
        json.dump({"enabled": True, "pkg": d["pkg"], "driver": {"kind": "package", "icd": "stock-26.3.2"}}, fh)
    assert games.driver_choices(ctx)["defaults"]["selected"] == "custom"   # the 26.3.2 build is not Stable


def test_global_enable_with_an_id(d, tree):
    ctx, f = d["ctx"], d["f"]
    res = games.global_enable(ctx, "stable", runner=Systemd())
    assert res["status"]["ok"]
    cfg = globalmode.load_config(f)
    assert cfg["driver"] == {"kind": "stable", "icd": None} and cfg["driver_saved"] and cfg["enabled"]
    with pytest.raises(ValueError):
        games.global_enable(ctx, "perf", runner=Systemd())
    assert installer.Manifest(ctx.paths.manifest).scoped("global")
