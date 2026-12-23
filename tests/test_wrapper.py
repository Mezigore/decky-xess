"""bin/decky-xess-run with a stand-in for xmx-stock.sh that only reports what it was given."""

import os
import subprocess
import sys

import pytest

from decky_xess import games, globalmode, shims, state
from decky_xess.package import Paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAPPER = os.path.join(ROOT, "bin", "decky-xess-run")
REPORT = ('#!/bin/bash\n{ echo "XMX $*"; env | grep -E "^(XESS|XESS_FG|XMX_STOCK_ICD|VK_DRIVER_FILES)=" | sort; } '
          '> "$OUT"\n')
GAME = '#!/bin/bash\necho "GAME $*" > "$OUT"\n'


@pytest.fixture
def setup(tree):
    paths = Paths(tree.home)
    pkg = tree.package(paths.pkg_root)
    with open(os.path.join(pkg, "xmx-stock.sh"), "w") as f:
        f.write(REPORT)
    game = os.path.join(tree.root, "game.sh")
    with open(game, "w") as f:
        f.write(GAME)
    os.chmod(game, 0o755)
    return tree, paths, pkg, game


def run(tree, args, appid="1091500", **env):
    out = os.path.join(tree.root, "out.txt")
    if os.path.exists(out):
        os.unlink(out)
    # CI's Python image has no /usr/bin/python3: the helper runs with this test's interpreter
    e = {"PATH": "/usr/bin:/bin", "HOME": tree.home, "OUT": out, "DECKY_XESS_PYTHON": sys.executable}
    if appid:
        e["SteamAppId"] = appid
    e.update(env)
    p = subprocess.run(["bash", WRAPPER] + args, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    text = open(out).read() if os.path.exists(out) else ""
    return p.returncode, text, p.stderr.decode()


def conf(paths, pkg, require=False, **settings):
    s = dict(state.DEFAULT_SETTINGS, xmx=True)
    s.update(settings)
    if s["inject"] or s["fsr_xess"]:
        globalmode.install_cli(globalmode.Files(paths), games.PY_MODULES)
        s["install_path"] = os.path.join(paths.home, ".local/share/Steam/steamapps/common/Cyberpunk 2077")
    state.write_conf(paths, 1091500, s, pkg, require_xmx=require)


def result(paths):
    return state.read_conf(os.path.join(paths.runs, "1091500.run")).get("RESULT")


def test_no_app_id(setup):
    tree, paths, pkg, game = setup
    rc, out, err = run(tree, [game, "-a"], appid="")
    assert out == "GAME -a\n" and "no Steam app id" in err
    assert not os.path.exists(paths.runs)


def test_no_settings(setup):
    tree, paths, pkg, game = setup
    rc, out, err = run(tree, [game, "x y"])
    assert out == "GAME x y\n" and result(paths) == "unchanged: no settings for app 1091500"


def test_private_run_record_without_changing_game_umask(setup):
    tree, paths, pkg, game = setup
    os.makedirs(paths.runs)
    rec = os.path.join(paths.runs, "1091500.run")
    open(rec, "w").close()
    os.chmod(rec, 0o644)
    old = os.umask(0o022)
    try:
        assert run(tree, [game])[0] == 0
    finally:
        os.umask(old)
    assert os.stat(rec).st_mode & 0o777 == 0o600
    assert os.stat(os.path.join(tree.root, "out.txt")).st_mode & 0o777 == 0o644


def test_custom_xdg_data_home_still_reads_plugin_settings(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True)
    rc, out, err = run(tree, [game], XDG_DATA_HOME=os.path.join(tree.home, "custom"))
    assert rc == 0 and out.startswith("XMX ") and result(paths) == "layer"


def test_through_xmx_stock(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, fg=3, xess_latest=True)
    rc, out, err = run(tree, [game, "--launcher-skip", "two words"])
    assert rc == 0
    assert out.splitlines() == ["XMX %s --launcher-skip two words" % game, "XESS=latest", "XESS_FG=3"]
    assert result(paths) == "layer"
    assert "through %s/xmx-stock.sh, XESS_FG=3, XESS=latest" % pkg in err


def test_launch_options_win(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, fg=4, xess_latest=True)
    rc, out, err = run(tree, [game], XESS_FG="5", XESS="dp4a")
    assert "XESS_FG=5" in out and "XESS=dp4a" in out


def test_off_and_bad_values(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, xmx=False)
    assert run(tree, [game])[1] == "GAME \n"
    with open(state.conf_path(paths, 1091500), "w") as f:
        f.write("XMX=1\nPKG=%s\nXESS_FG=9\nXESS=auto\nOTHER=$(touch /tmp/x)\n" % pkg)
    rc, out, err = run(tree, [game])
    assert out.splitlines() == ["XMX %s" % game]
    assert "XESS_FG=9" in err and "XESS=auto" in err


@pytest.mark.parametrize("require", [False, True])
@pytest.mark.parametrize("missing", ["layer/libVkLayer_xess_xmx.so", "igc", "xmx-stock.sh"])
def test_missing_parts(setup, missing, require):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require)
    p = os.path.join(pkg, missing)
    if os.path.isdir(p):
        import shutil
        shutil.rmtree(p)
    else:
        os.unlink(p)
    rc, out, err = run(tree, [game])
    if require:
        assert rc == 1 and out == "" and result(paths).startswith("refused:") and "does not start" in err
    else:
        assert out == "GAME \n" and result(paths).startswith("unchanged:")


def test_proton_without_the_shim(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True)
    proton = os.path.join(tree.proton, "proton")
    rc, out, err = run(tree, [game, proton, "waitforexitandrun", "game.exe"])
    assert rc == 1 and out == "" and "Proton's own" in err
    with open(os.path.join(tree.proton, shims.PROTON_IGDEXT), "wb") as f:
        f.write(b"MZ IGDEXT_ shim")
    rc, out, err = run(tree, [game, proton, "waitforexitandrun", "game.exe"])
    assert out.startswith("XMX ")


def test_stock_icd_from_the_driver_list(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg)
    rad = tree.icd("radeon_icd.x86_64.json", "lib/libvulkan_radeon.so")
    i32 = tree.icd("intel_icd.i686.json", "lib32/libvulkan_intel.so", arch="32")
    i64 = tree.icd("intel_icd.x86_64.json", "lib64/libvulkan_intel.so")
    custom = tree.icd("my_main.json", "main/libvulkan_intel.so", where="main")
    has = tree.icd("intel_hasvk_icd.x86_64.json", "lib64/libvulkan_intel_hasvk.so")
    rc, out, err = run(tree, [game], VK_DRIVER_FILES=":".join([rad, i32, has, i64]))
    assert "XMX_STOCK_ICD=%s:%s" % (i64, i32) in out.splitlines()
    rc, out, err = run(tree, [game], VK_DRIVER_FILES=custom)
    assert "XMX_STOCK_ICD=%s" % custom in out.splitlines()
    rc, out, err = run(tree, [game], VK_DRIVER_FILES=i64, XMX_STOCK_ICD="/given.json")
    assert "XMX_STOCK_ICD=/given.json" in out.splitlines()
    rc, out, err = run(tree, [game])
    assert not any(ln.startswith("XMX_STOCK_ICD=") for ln in out.splitlines())


def test_no_command(setup):
    tree = setup[0]
    rc, out, err = run(tree, [])
    assert rc == 2 and "no command" in err


def test_global_mode_and_injection(setup, tree):
    tree, paths, pkg, game = setup
    gdir = os.path.join(tree.root, "gamedir")
    os.makedirs(gdir)
    conf(paths, pkg, require=True, xmx=False, inject=True, inject_dir=gdir)
    # no layer in the session, no XMX for the game: refused, the game does not start
    rc, out, err = run(tree, [game])
    assert rc == 1 and "XMX is off in this session" in err and result(paths).startswith("refused:")
    # the session's layer (global mode) but OptiScaler's files gone: refused
    layer = {"VK_LOADER_LAYERS_ENABLE": "OTHER,VK_LAYER_XESS_xmx"}
    rc, out, err = run(tree, [game], **layer)
    assert rc == 1 and "dxgi.dll missing" in err
    for f in ("dxgi.dll", "OptiScaler.ini"):
        open(os.path.join(gdir, f), "w").close()
    rc, out, err = run(tree, [game, "-x"], WINEDLLOVERRIDES="foo=b", **layer)
    assert rc == 0 and out == "GAME -x\n" and result(paths) == "session+optiscaler"
    rec = state.read_conf(os.path.join(paths.runs, "1091500.run"))
    assert rec["WINEDLLOVERRIDES"] == "dxgi=n,b;foo=b"
    # XMX per game without the session's layer: through xmx-stock.sh, with the override
    conf(paths, pkg, require=True, xmx=True, inject=True, inject_dir=gdir)
    rc, out, err = run(tree, [game])
    assert out.startswith("XMX ") and result(paths) == "layer+optiscaler"


def test_overlay_only(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, xmx=False, overlay=True)
    os.makedirs(os.path.join(paths.base, "run"), exist_ok=True)
    overlay = os.path.join(paths.base, "run", "overlay-1091500.conf")
    with open(overlay, "w") as f:
        f.write("custom_text=previous run\n")
    cli = os.path.join(paths.bin, "decky-xess-global")
    os.makedirs(paths.bin, exist_ok=True)
    with open(cli, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(cli, 0o755)
    show = ('#!/bin/bash\necho "GAME $MANGOHUD $MANGOHUD_CONFIGFILE" > "$OUT"\n')
    with open(game, "w") as f:
        f.write(show)
    rc, out, err = run(tree, [game])
    assert rc == 0 and result(paths) == "overlay"
    assert open(overlay).read() == "custom_text=decky-xess: starting\n"
    assert out.split() == ["GAME", "1", os.path.join(paths.base, "run", "overlay-1091500.conf")]
    rc, out, err = run(tree, [game], MANGOHUD_CONFIG="no_display")
    assert out.split() == ["GAME"] and "MANGOHUD_CONFIG is set" in err


@pytest.mark.parametrize("inject", [True, False])
def test_anticheat_added_after_setup(setup, inject):
    tree, paths, pkg, game = setup
    root = os.path.join(tree.common, "Cyberpunk 2077")
    exe = os.path.join(root, "bin", "x64")
    for name in ("dxgi.dll", "OptiScaler.ini"):
        open(os.path.join(exe, name), "w").close()
    conf(paths, pkg, inject=inject, inject_dir=exe, fsr_xess=not inject, fg=0 if inject else 3)
    assert run(tree, [game])[0] == 0
    os.makedirs(os.path.join(root, "a/b/c/d/e/f/EasyAntiCheat"))
    rc, out, err = run(tree, [game])
    assert rc == 1 and not out and "EasyAntiCheat" in err
    assert result(paths).startswith("refused: anti-cheat: EasyAntiCheat")


def test_anticheat_uses_current_folder_and_needs_helper(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, fg=2, fsr_xess=True)
    moved = os.path.join(tree.root, "new install")
    os.makedirs(os.path.join(moved, "BattlEye"))
    assert run(tree, [game], STEAM_COMPAT_INSTALL_PATH=moved)[0] == 1
    assert "BattlEye" in result(paths)
    os.unlink(globalmode.Files(paths).cli)
    assert run(tree, [game])[0] == 1 and result(paths).startswith("refused: anti-cheat")


def test_wrapper_passes_only_the_path_it_scanned(setup):
    tree, paths, pkg, game = setup
    with open(game, "w") as f:
        f.write('#!/bin/bash\necho "${DECKY_XESS_ANTICHEAT_CLEAR:-unset}" > "$OUT"\n')
    env = {"VK_LOADER_LAYERS_ENABLE": "VK_LAYER_XESS_xmx", "DECKY_XESS_ANTICHEAT_CLEAR": "inherited"}
    conf(paths, pkg, xmx=False, fg=2)
    assert run(tree, [game], **env)[1] == "unset\n"
    conf(paths, pkg, xmx=False, fg=2, fsr_xess=True)
    assert run(tree, [game], **env)[1] == os.path.join(tree.common, "Cyberpunk 2077") + "\n"
    moved = os.path.join(tree.root, "new install")
    os.mkdir(moved)
    assert run(tree, [game], STEAM_COMPAT_INSTALL_PATH=moved, **env)[1] == moved + "\n"


def test_only_clear_scan_with_success_allows_start(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, fg=2, fsr_xess=True)
    for answer, code, expected in (("clear", 0, 0), ("clear", 1, 1), ("null", 0, 1), ("BattlEye", 1, 1)):
        with open(globalmode.Files(paths).cli, "w") as f:
            # the wrapper runs the helper with $DECKY_XESS_PYTHON, so the stand-in is Python too
            f.write("import sys\nprint('loader message', file=sys.stderr)\nprint(%r)\nsys.exit(%d)\n"
                    % (answer, code))
        assert run(tree, [game])[0] == expected
    assert "BattlEye" in result(paths) and "loader message" not in result(paths)


def test_old_settings_combining_injection_and_frame_generation(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True, inject=True, fg=3)
    rc, out, err = run(tree, [game])
    assert rc == 1 and not out and "cannot run together" in err and result(paths).startswith("refused:")


def test_frame_generation_only(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True, xmx=False, fg=3, fsr_xess=True)
    show = '#!/bin/bash\necho "GAME $XESS_FG $FSR" > "$OUT"\n'
    with open(game, "w") as f:
        f.write(show)
    rc, out, err = run(tree, [game], VK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx")
    assert rc == 0 and out.split() == ["GAME", "3", "xess"] and result(paths) == "session+fg"
    rc, out, err = run(tree, [game], XESS_FG="4", FSR="off", VK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx")
    assert out.split() == ["GAME", "4", "off"]


@pytest.mark.parametrize("fsr", [False, True])
def test_frame_generation_without_session_refused(setup, fsr):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True, xmx=False, fg=3, fsr_xess=fsr)
    rc, out, err = run(tree, [game])
    assert rc == 1 and not out and "XMX is off in this session" in err and result(paths).startswith("refused:")


@pytest.mark.parametrize("missing", ["layer/libVkLayer_xess_xmx.so", "layer/VkLayer_xess_xmx.json",
                                     "tools/cm-compile.sh", "igc/neo/bin/ocloc-25.18.1"])
def test_session_lost_component(setup, missing):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True, xmx=False, fg=4, overlay=True)
    os.unlink(os.path.join(pkg, missing))
    rc, out, err = run(tree, [game], VK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx")
    assert rc == 1 and not out and result(paths).startswith("refused:")


def test_actual_proton_hides_intel(setup):
    tree, paths, pkg, game = setup
    conf(paths, pkg, require=True, xmx=False, fg=2)
    dxgi = os.path.join(tree.proton, shims.DXVK_DXGI)
    os.makedirs(os.path.dirname(dxgi))
    with open(os.path.join(tree.proton, shims.PROTON_IGDEXT), "wb") as f:
        f.write(b"MZ IGDEXT_ shim")
    with open(dxgi, "wb") as f:
        f.write(b"MZ\0Detected XeSS usage, hiding Intel GPU Vendor")
    args = [game, os.path.join(tree.proton, "proton")]
    rc, out, err = run(tree, args, VK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx")
    assert rc == 1 and not out and "DXVK hides" in err and result(paths).startswith("refused:")
    with open(dxgi, "ab") as f:
        f.write(b"\0XeSS version info")
    assert run(tree, args, VK_LOADER_LAYERS_ENABLE="VK_LAYER_XESS_xmx")[0] == 0
