#!/usr/bin/env python3
"""Development helper (not part of the plugin): writes tools/preview/fixtures.json, the backend answers the preview
scenarios use, with the plugin's own Python code (report.game_report, games.global_status, runs.run_result) run on
a made-up Steam folder (tests/conftest.py's tree plus the games below). Paths are rewritten to /home/deck.

  .venv/bin/python tools/preview/fixtures.py   (any Python 3.9+ with pytest: it uses the tests' helpers)

Only the clock is not real: run times are fixed so that the file does not change between runs."""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "py_modules"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from conftest import make_tree  # noqa: E402
from pe_builder import write_pe  # noqa: E402
from decky_xess import games, globalmode, installer, inventory, optiscaler, report, runs, shims, state, verify  # noqa: E402
from decky_xess.package import SHIM_MARK  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures.json")
# 2026-12-23 12:50 local time: the last run of every game that ran
LAST_RUN = time.mktime((2026, 12, 23, 12, 50, 0, 0, 0, -1))

# appid: (name, installdir, {relative path: PE version or None for a plain file}, Proton prefix)
GAMES = {
    1593500: ("God of War", "GodOfWar", {"GoW.exe": None, "nvngx_dlss.dll": "3.7.20.0",
                                         "ffx_fsr2_api_x64.dll": "2.2.0.0"}, True),
    2124490: ("SILENT HILL 2", "SHProto", {"SHProto/Binaries/Win64/SHProto-Win64-Shipping.exe": None,
                                           "SHProto/Binaries/Win64/libxess.dll": "1.3.1.0",
                                           "SHProto/Binaries/Win64/nvngx_dlss.dll": "3.7.10.0",
                                           "SHProto/Binaries/Win64/amd_fidelityfx_dx12.dll": "3.1.1.0"}, True),
    367520: ("Hollow Knight", "Hollow Knight", {"hollow_knight.x86_64": None, "UnityPlayer.so": None}, False),
    594650: ("Hunt: Showdown 1896", "Hunt Showdown", {"HuntGame.exe": None, "nvngx_dlss.dll": "3.5.0.0",
                                                     "ffx_fsr2_api_x64.dll": "2.2.1.0",
                                                     "EasyAntiCheat/Settings.json": None}, True),
    2144740: ("Ghostrunner 2", "Ghostrunner2", {"Ghostrunner2/Binaries/Win64/Ghostrunner2-Win64-Shipping.exe": None,
                                                "Ghostrunner2/Binaries/Win64/libxess.dll": "1.3.0.0"}, True),
    1086940: ("Baldur's Gate 3", "Baldurs Gate 3", {"bin/bg3_dx11.exe": None, "bin/nvngx_dlss.dll": "3.5.10.0",
                                                    "bin/ffx_fsr2_api_x64.dll": "2.2.1.0"}, True),
    750920: ("Shadow of the Tomb Raider", "Shadow of the Tomb Raider", {"SOTTR.exe": None, "libxess.dll": "1.1.0.0",
                                                                        "nvngx_dlss.dll": "2.4.12.0",
                                                                        "ffx_fsr2_api_x64.dll": "2.1.2.0"}, True),
    990080: ("Hogwarts Legacy", "Hogwarts Legacy", {"Phoenix/Binaries/Win64/HogwartsLegacy.exe": None,
                                                    "Phoenix/Binaries/Win64/nvngx_dlss.dll": "3.1.13.0",
                                                    "Phoenix/Binaries/Win64/ffx_fsr2_api_x64.dll": "2.1.2.0"}, True),
    # Unreal Engine 4: both APIs in the executable, DirectX 11 by default
    1310410: ("Alone in the Dark", "Alone in the Dark",
              {"AloneInTheDark/Binaries/Win64/AloneInTheDark-Win64-Shipping.exe": b"MZ D3D11CreateDevice\0D3D12CreateDevice\0",
               "AloneInTheDark/Binaries/Win64/nvngx_dlss.dll": "3.7.10.0"}, True),
}
# Alone in the Dark on the Atlas, 2026-12-28: started 17:19, the GPU hung at 17:22:13 on the system's Mesa 26.3.2,
# Steam saw it exit at 17:23
AITD_START = time.mktime((2026, 12, 28, 17, 19, 0, 0, 0, -1))
AITD_HANG = AITD_START + 193.5
AITD_END = AITD_START + 240
# the kernel's lines, exactly as on the device (journalctl -k -o short-unix); the PID is Wine's game process
AITD_KERNEL = [
    "%.6f bazzite kernel: xe 0000:00:02.0: [drm] Tile0: GT0: Engine reset: engine_class=rcs, logical_mask: 0x1, "
    "guc_id=40, state=0x209" % AITD_HANG,
    "%.6f bazzite kernel: xe 0000:00:02.0: [drm] Tile0: GT0: Timedout job: seqno=4769, lrc_seqno=4769, guc_id=40, "
    "flags=0x0 in AloneInTheDark- [129941]" % (AITD_HANG + 0.000412),
]
# OptiScaler's log of Alone in the Dark on the Atlas, 2026-12-28 (injected for DX12 only, the game ran DirectX 11)
FSR22_LOG = r"""[17:21:38.326905] [I] Upscalers.Dx12Upscaler: xess
[17:21:38.475848] [I] XeSSProxy::InitXeSS Loaded from G:\...\Binaries\Win64\libxess.dll
[17:21:38.477507] [I] XeSSProxy::InitXeSSDx11 LoadResult: false
[17:21:40.456856] [I] DxgiFactoryHooks::CreateSwapChainForHwnd Failed to get ID3D12CommandQueue from pDevice, creating Dx11 swapchain!
[17:21:42.640010] [I] NVSDK_NGX_D3D11_Init_Ext SDK: 15
[17:22:01.054940] [I] NVSDK_NGX_D3D11_CreateFeature HandleId: 1000000
[17:22:01.054948] [I] NVSDK_NGX_D3D11_CreateFeature Creating new fsr22 feature
[17:22:01.055029] [I] IFeature::SetInitParameters Render Resolution: 1279x800, Display Resolution 1920x1200, Quality: 2
"""
# Games on the made-up Steam folder that the plugin set up through a Proton (the shim in their prefix)
PROTON_GAMES = (1091500, 1182900, 1593500, 2124490, 594650, 2144740, 1086940, 990080, 750920, 1310410)


def confirmed(ctx):
    """The launch options record after the plugin's wrapper was confirmed in Steam."""
    return {"original": "", "applied": ctx.paths.wrapper + " %command%", "pending": None, "added": None,
            "had_command": False, "removing": None}


def add_game(tree, appid, name, folder, files, prefix):
    apps = os.path.join(tree.steam, "steamapps")
    with open(os.path.join(apps, "appmanifest_%d.acf" % appid), "w") as f:
        f.write('"AppState"\n{\n\t"appid"\t\t"%d"\n\t"name"\t\t"%s"\n\t"StateFlags"\t\t"4"\n\t"installdir"\t\t"%s"\n}\n'
                % (appid, name, folder))
    for rel, version in files.items():
        path = os.path.join(apps, "common", folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(version, bytes):
            with open(path, "wb") as f:
                f.write(version)
        elif version:
            write_pe(path, version)
        else:
            with open(path, "wb") as f:
                f.write(b"MZ D3D12CreateDevice\0" + b"\0" * 64 if rel.endswith(".exe") else b"{}")
        os.utime(path, (LAST_RUN - 86400, LAST_RUN - 86400))
    if prefix:
        cd = tree.compatdata(appid)
        os.makedirs(os.path.join(shims.system32(cd), "DriverStore", "FileRepository"), exist_ok=True)
        with open(os.path.join(cd, "config_info"), "w") as f:
            f.write("11.0-100\n%s/files/share/fonts/\n" % tree.proton)


def compat_mapping(tree, appid, tool):
    path = os.path.join(tree.steam, "config", "config.vdf")
    with open(path) as f:
        text = f.read()
    entry = '\t\t\t\t\t"%d"\n\t\t\t\t\t{\n\t\t\t\t\t\t"name"\t\t"%s"\n\t\t\t\t\t\t"config"\t\t""\n' \
            '\t\t\t\t\t\t"priority"\t\t"250"\n\t\t\t\t\t}\n' % (appid, tool)
    marker = '"CompatToolMapping"\n\t\t\t\t{\n'
    with open(path, "w") as f:
        f.write(text.replace(marker, marker + entry))


def tools(paths):
    d = optiscaler.tool_dirs(paths)
    for name in ("OptiScaler.dll", "OptiScaler.ini", "fakenvapi.dll", "fakenvapi.ini"):
        os.makedirs(d["optiscaler"], exist_ok=True)
        with open(os.path.join(d["optiscaler"], name), "w") as f:
            f.write("stand-in\n")
    write_pe(os.path.join(d["optiscaler"], "libxess.dll"), "2.0.2.68")
    os.makedirs(os.path.dirname(d["optipatcher"]), exist_ok=True)
    with open(d["optipatcher"], "w") as f:
        f.write("stand-in\n")


def steam_process(tree, env):
    proc = os.path.join(tree.root, "proc")
    shutil.rmtree(proc, ignore_errors=True)
    os.makedirs(os.path.join(proc, "100"))
    with open(os.path.join(proc, "100", "comm"), "w") as f:
        f.write("steam\n")
    with open(os.path.join(proc, "100", "environ"), "wb") as f:
        f.write(b"".join(("%s=%s" % kv).encode() + b"\0" for kv in sorted(env.items())))


def inject(ctx, tree, appid, exe_dir, exe, setup=True, dx11=False, **extra):
    """What enable_inject leaves: the settings, the launch helper's file and OptiScaler in the game folder
    (setup=False: those files went missing since; dx11: with the bridge and Dx11Upscaler=xess)."""
    g = report.installed(ctx, appid)
    folder = os.path.realpath(os.path.join(g["install_path"], exe_dir))
    s = dict(state.DEFAULT_SETTINGS, inject=True, inject_dir=folder, inject_exe=exe, install_path=g["install_path"],
             **extra)
    state.save_game(ctx.paths, {"appid": appid, "name": g["name"], "install_path": g["install_path"], "settings": s,
                                "options": confirmed(ctx)})
    state.write_conf(ctx.paths, appid, s, ctx.paths.pkg_dir())
    if setup:
        # as inject() records them, so that they are the plugin's own (DirectX 12 only: Dx11Upscaler left alone)
        m = installer.Manifest(ctx.paths.manifest)
        sc = optiscaler.scope(appid)
        installer.put_text("stand-in\n", os.path.join(folder, "dxgi.dll"), sc, m)
        installer.put_text("[Upscalers]\nDx11Upscaler=%s\nDx12Upscaler=xess\n" % ("xess" if dx11 else "auto"),
                           os.path.join(folder, "OptiScaler.ini"), sc, m)
        if dx11:
            installer.put_text("stand-in\n", os.path.join(folder, optiscaler.BRIDGE), sc, m)
        installer.note_generated(os.path.join(folder, "OptiScaler.log"), sc, m)


def settings(ctx, appid, **values):
    g = report.installed(ctx, appid)
    s = dict(state.DEFAULT_SETTINGS, install_path=g["install_path"], **values)
    state.save_game(ctx.paths, {"appid": appid, "name": g["name"], "install_path": g["install_path"], "settings": s,
                                "options": confirmed(ctx)})
    state.write_conf(ctx.paths, appid, s, ctx.paths.pkg_dir())


def ran(ctx, tree, appid, log=None, text="[info] FSR inputs ready\n[info] Creating new xess upscaler, render resolution "
                                             "1280x800\n", options=None, start=LAST_RUN, end=LAST_RUN + 1800,
        process=None):
    """A run through the plugin's launch helper that passed the XMX self-test, then the plugin's check after it
    (log: the folder of OptiScaler's log, text: what it says; options: Steam's launch options at the start;
    process: (pid, Windows path of the executable, comm) of the game as Wine ran it)."""
    verify_dir = os.path.join(tree.compatdata(appid), "pfx", "drive_c", "igdext_kernels")
    os.makedirs(verify_dir, exist_ok=True)
    os.makedirs(ctx.paths.runs, exist_ok=True)
    with open(verify.run_path(ctx.paths, appid), "w") as f:
        f.write("START=%d\nRESULT=layer\n" % start)
    canary = os.path.join(verify_dir, "anv_canary")
    with open(canary, "w") as f:
        f.write("x")
    os.utime(canary, (start + 40, start + 40))
    if log:
        with open(os.path.join(log, "OptiScaler.log"), "w") as f:
            f.write(text)
        os.utime(os.path.join(log, "OptiScaler.log"), (start + 30, start + 30))
    st = state.load_game(ctx.paths, appid)
    if st.get("updated"):
        st["updated"] = start - 600
        with open(state.game_path(ctx.paths, appid), "w") as f:
            json.dump(st, f)
    # Steam's start notification, the game's process while it ran, the exit
    runs.launch_check(ctx, appid, ctx.paths.wrapper + " %command%" if options is None else options, start)
    if process:
        pid, exe, comm = process
        d = os.path.join(ctx.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(exe.encode() + b"\0")
        with open(os.path.join(d, "comm"), "w") as f:
            f.write(comm + "\n")
        ctx.watches[appid].scan()
        shutil.rmtree(d)
    result = runs.run_result(ctx, appid, start, end)
    result.pop("notice"), result.pop("offer_main")
    result["time"] = end + 5 if start != LAST_RUN else LAST_RUN + 3600
    verify.save_result(ctx.paths, result)
    return result


def installed(ctx, tree, pkg, alone_options):
    """Installed: Game Mode still on the older release 20261219 (an update to the pinned one), its XeSS SDK without
    libxell.dll (Repair), AMD's loader not fetched (not needed), Alone in the Dark's files without the bridge its
    DirectX 11 run needs and Proton Experimental in place of Steam's default."""
    for rel in ("igc/igc/local/lib/libigc.so.2.10.10", "xess/libxess_dx11.dll", "xess/libxess_fg.dll",
                "tools/get-igc.sh", "tools/get-xess.sh", "tools/get-ffx.sh"):
        os.makedirs(os.path.dirname(os.path.join(pkg, rel)), exist_ok=True)
        with open(os.path.join(pkg, rel), "w") as fh:
            fh.write("stand-in\n")
    write_pe(os.path.join(pkg, "xess", "libxess.dll"), "2.0.2.68")
    shutil.rmtree(os.path.join(pkg, "ffx"))
    os.rename(pkg, os.path.join(os.path.dirname(pkg), "xess-xmx-linux-20261219"))
    os.makedirs(ctx.paths.downloads, exist_ok=True)
    with open(os.path.join(ctx.paths.downloads, os.path.basename(optiscaler.OPTISCALER["url"])), "w") as fh:
        fh.write("stand-in\n")
    # the stand-in OptiPatcher is the pinned file
    with open(optiscaler.tool_dirs(ctx.paths)["optipatcher"], "rb") as fh:
        optiscaler.OPTIPATCHER = dict(optiscaler.OPTIPATCHER, sha256=hashlib.sha256(fh.read()).hexdigest())
    f = globalmode.Files(ctx.paths)
    for unit in (f.path_unit, f.service_unit):
        with open(unit, "w") as fh:
            fh.write("[Unit]\n")
    games.remember_compat(ctx, 1310410, "", "proton_experimental")
    out = {"all": inventory.overview(ctx),
           "alone": inventory.overview(ctx, 1310410, alone_options, "proton_experimental")}
    for inv in out.values():
        inv["checked_at"] = AITD_END + 300
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="decky-xess-fixtures-")
    try:
        out = build(tmp)
    finally:
        shutil.rmtree(tmp)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
        f.write("\n")
    print(OUT)


def build(tmp):
    tree = make_tree(tmp)
    for appid, (name, folder, files, prefix) in GAMES.items():
        add_game(tree, appid, name, folder, files, prefix)
    write_pe(os.path.join(tree.common, "Cyberpunk 2077", "bin", "x64", "amd_fidelityfx_dx12.dll"), "3.1.2.0")
    cyberpunk = os.path.join(tree.common, "Cyberpunk 2077", "bin", "x64", "Cyberpunk2077.exe")
    with open(cyberpunk, "wb") as fh:
        fh.write(b"MZ D3D12CreateDevice\0" + b"\0" * 64)
    os.utime(cyberpunk, (LAST_RUN - 86400, LAST_RUN - 86400))
    compat_mapping(tree, 1593500, "proton_experimental")
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2",
                      where="usr/share/vulkan/icd.d")
    # David's Mesa main build in the home folder, as on the Atlas
    tree.icd("intel_icd.x86_64.json", "home/mesa-main-c3d4571/lib64/libvulkan_intel.so",
             "Mesa 27.0.0-devel (git-c3d4571baa)", where="home/mesa-main-c3d4571/share/vulkan/icd.d")
    os_release = os.path.join(tree.root, "etc", "os-release")
    os.makedirs(os.path.dirname(os_release))
    with open(os_release, "w") as fh:
        fh.write('NAME="Bazzite"\n')
    steam_process(tree, {"HOME": tree.home})
    ctx = report.Context(tree.home, steam_root=tree.steam, sys_drm=tree.sysfs("0x64a0"), system_icd=sysicd,
                         lib_dirs=(os.path.join(tree.root, "usr", "lib64"),), proc=os.path.join(tree.root, "proc"),
                         os_release=os_release, kernel_log=lambda start, end: [])
    f = globalmode.Files(ctx.paths)
    wrapper = ctx.paths.wrapper + " %command%"
    out = {"games": report.list_games(ctx), "global": {}, "reports": {}, "overview": {}, "cards": {}, "drivers": {},
           "runs": {}}

    def rep(key, appid, options=wrapper, tool="proton_experimental", checked=LAST_RUN + 7200):
        """running: the preview answers with the value the panel asks with."""
        ctx.invalidate()
        out["reports"][key] = r = report.game_report(ctx, appid, options, False, tool)
        if r.get("found"):
            r["checked_at"] = checked

    def status(key):
        """The session's state, and the Games tab in it: the overview (no card cached yet), then every card."""
        ctx.invalidate()
        out["global"][key] = games.global_status(ctx)
        out["overview"][key] = report.games_overview(ctx)
        out["cards"][key] = {}
        for g in out["overview"][key]:
            ctx.invalidate()
            out["cards"][key][str(g["appid"])] = report.game_card(ctx, g["appid"])
        ctx.invalidate()

    # First run: nothing installed.
    status("none")
    rep("cyberpunk-first", 1091500, options="", tool="")

    # The package and the OptiScaler tools are downloaded; XMX for every game is still off.
    pkg = tree.package(ctx.paths.pkg_root, stable="Mesa 26.3.3")
    # the package's DirectX 11 bridge, and AMD's FidelityFX loader fetched for FSR 3.1 frame generation
    for rel in ("dx11bridge/libxess_dx11.dll", "ffx/amd_fidelityfx_loader_dx12.dll"):
        os.makedirs(os.path.dirname(os.path.join(pkg, rel)), exist_ok=True)
        with open(os.path.join(pkg, rel), "w") as fh:
            fh.write("stand-in\n")
    tools(ctx.paths)
    os.makedirs(ctx.paths.bin, exist_ok=True)
    with open(ctx.paths.wrapper, "w") as fh:
        fh.write("#!/bin/sh\n")
    exe = os.path.join(tree.common, "APlagueTaleRequiem", "x64", "APlagueTaleRequiem_x64.exe")
    with open(exe, "wb") as fh:
        fh.write(b"MZ D3D12CreateDevice\0")
    os.utime(exe, (LAST_RUN - 86400, LAST_RUN - 86400))
    inject(ctx, tree, 1182900, "x64", "APlagueTaleRequiem_x64.exe")
    status("off")
    rep("plague-inject-off", 1182900)

    # XMX for every game switched on, before the Game Mode restart.
    choice = {"kind": "system", "icd": None}
    cfg = {"enabled": True, "pkg": ctx.paths.pkg_dir(), "driver": choice, "xess_latest": True}
    globalmode.save_config(f, cfg)
    os.makedirs(f.dropin_dir, exist_ok=True)
    with open(f.dropin, "w") as fh:
        fh.write("[Service]\nEnvironmentFile=-%s\n" % f.session_env)
    status("restart")
    rep("cyberpunk-restart", 1091500, options="", tool="")

    # After the restart: the layer is in Steam's environment, the session check passed, every Proton is shimmed.
    steam_process(tree, dict(globalmode.session_vars(f, globalmode.load_config(f), ctx.paths.pkg_dir(), sysicd),
                             HOME=tree.home))
    os.makedirs(f.run, exist_ok=True)
    with open(f.status, "w") as fh:
        json.dump({"ok": True, "reason": "XMX check passed: the layer answered XeSS's self-test", "time": LAST_RUN - 7200},
                  fh)
    igdext = os.path.join(tree.proton, shims.PROTON_IGDEXT)
    with open(igdext, "wb") as fh:
        fh.write(b"MZ " + SHIM_MARK)
    for appid in PROTON_GAMES:
        faux = os.path.join(shims.system32(tree.compatdata(appid)), "DriverStore", "FileRepository", "igd_faux.inf_1")
        os.makedirs(faux, exist_ok=True)
        with open(os.path.join(faux, "igdext64.dll"), "wb") as fh:
            fh.write(b"MZ " + SHIM_MARK)
    out["global"]["active"] = games.global_status(ctx)

    ran(ctx, tree, 1091500)
    rep("cyberpunk-verified", 1091500, options="", tool="")
    rep("plague-inject-active", 1182900)

    gow = os.path.join(tree.steam, "steamapps", "common", "GodOfWar")
    inject(ctx, tree, 1593500, "", "GoW.exe", dx11=True)
    games.remember_compat(ctx, 1593500, "proton_11", "proton_experimental")
    ran(ctx, tree, 1593500, log=gow)
    rep("gow-verified", 1593500)

    settings(ctx, 2124490, fg=2)
    ran(ctx, tree, 2124490)
    rep("sh2-fg", 2124490)

    rep("hollow-knight", 367520, options="", tool="")
    rep("hunt-eac", 594650, options="", tool="")
    ran(ctx, tree, 750920)
    rep("sotr-verified", 750920, options="", tool="")
    inject(ctx, tree, 990080, "Phoenix/Binaries/Win64", "HogwartsLegacy.exe", setup=False)
    # injected for DX12 only (before both APIs), the game ran DirectX 11: OptiScaler used FSR 2.2
    alone = os.path.join("AloneInTheDark", "Binaries", "Win64")
    inject(ctx, tree, 1310410, alone, "AloneInTheDark-Win64-Shipping.exe")
    # the system's driver typed into Steam by hand (Mesa main is the default for every game): the GPU hung on it
    alone_options = "VK_DRIVER_FILES=%s %s" % (sysicd, wrapper)
    folder = os.path.join(tree.common, "Alone in the Dark")
    ctx.kernel_log = lambda start, end: list(AITD_KERNEL)
    reply = ran(ctx, tree, 1310410, log=os.path.join(folder, alone), text=FSR22_LOG, options=alone_options,
                start=AITD_START, end=AITD_END,
                process=(129941, "Z:" + os.path.join(folder, alone, "AloneInTheDark-Win64-Shipping.exe").replace("/", "\\"),
                         "AloneInTheDark-"))
    ctx.kernel_log = lambda start, end: []
    out["runs"]["alone"] = runs._reply(ctx, 1310410, reply, report.start_snapshot(ctx, 1310410))
    rep("alone-fallback", 1310410, options=alone_options, checked=AITD_END + 300)
    status("active")
    out["games"] = report.list_games(ctx)
    # driverChoices: for all games, and for Alone in the Dark with the system's driver typed into Steam by hand
    out["drivers"]["all"] = games.driver_choices(ctx)
    out["drivers"]["alone-system"] = games.driver_choices(ctx, 1310410, "VK_DRIVER_FILES=%s %s" % (sysicd, wrapper))
    out["inventory"] = installed(ctx, tree, pkg, alone_options)

    text = json.dumps(out)
    for real, shown in ((tree.home, "/home/deck"), (tree.sdcard, "/run/media/deck/sdcard"), (tree.root, "")):
        text = text.replace(os.path.realpath(real), shown).replace(real, shown)
    return json.loads(text)


if __name__ == "__main__":
    main()
