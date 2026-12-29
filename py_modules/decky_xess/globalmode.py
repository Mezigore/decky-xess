"""XeSS on XMX for every game of the Game Mode session, managed by the plugin and fully undoable.

Modelled on xess-xmx-linux's own default install (session environment, the shim in every Proton and prefix, a
watcher for Proton updates and new prefixes, a check before each session that falls back to a working one), with
these differences:
- the variables reach the session through a drop-in for gamescope-session-plus@.service (Bazzite's Game Mode
  unit): an EnvironmentFile that an ExecStartPre check writes at every start of Game Mode. A check that fails
  (driver or layer missing, Mesa version or GPU the layer does not serve, vulkaninfo failing with the layer) leaves
  the file empty, so Game Mode starts as without the plugin, and records why: the panel shows it as an error.
- the session's Vulkan driver stays the system's unless the user picks one (drivers.py: the package's unpatched
  stable build, a Mesa main build, or a legacy ICD); a game's own VK_DRIVER_FILES keeps working, the layer goes
  with it. A driver saved while XMX is off gets a session of its own: the same drop-in and check, with only
  VK_DRIVER_FILES in the environment file (driver_only); switching XMX off keeps it.
- every file changed in Steam's folders is in the plugin's manifest (scope "global") and undone when switched off.
Nothing of this runs or changes until the user switches it on (developer writes) and Game Mode restarts."""

import glob
import json
import os
import shutil
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import driver, drivers, gpu, installer, launchopts, package, shims, state, steam, vdf
from .package import Paths
from .sysutil import atomic_write, clean_env, locked, mtime, run, sha256_file, state_lock, write_if_changed

SCOPE = "global"
SESSION_UNIT = "gamescope-session-plus@.service"
LAYER = "VK_LAYER_XESS_xmx"
VKD3D_OFF = "VK_EXT_descriptor_buffer,VK_EXT_descriptor_heap,VK_KHR_present_wait2"
ALT_EXT = "C:\\windows\\system32\\driverstore\\filerepository\\igd_faux.inf_1"
ICD_DIRS = ("/usr/share/vulkan/icd.d", "/usr/local/share/vulkan/icd.d", "/etc/vulkan/icd.d")
PACKAGE_DRIVERS = (package.PACKAGE["stable"],)   # the package's builds without the XMX patches: layer route
MARK = "DECKY_XESS_SESSION"   # in the environment file: "xmx" or "driver", so Steam's environment tells whose it is

Runner = Callable[..., Tuple[int, str]]


class Files:
    def __init__(self, paths: Paths, config_home: Optional[str] = None):
        cfg = config_home or os.path.join(paths.home, ".config")
        self.paths = paths
        self.config = os.path.join(paths.base, "global.json")
        self.run = os.path.join(paths.base, "run")
        self.session_env = os.path.join(self.run, "session.env")
        self.status = os.path.join(self.run, "session-status.json")
        self.force_fail = os.path.join(self.run, "force-check-fail")
        self.lib = os.path.join(paths.base, "lib")
        self.cli = os.path.join(paths.bin, "decky-xess-global")
        self.units = os.path.join(cfg, "systemd", "user")
        self.dropin_dir = os.path.join(self.units, SESSION_UNIT + ".d")
        self.dropin = os.path.join(self.dropin_dir, "50-decky-xess.conf")
        self.path_unit = os.path.join(self.units, "decky-xess-shim.path")
        self.service_unit = os.path.join(self.units, "decky-xess-shim.service")


def load_config(f: Files) -> Dict:
    try:
        with open(f.config, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    drv = data.get("driver") or {}
    kind = drv.get("kind", "system")
    saved = data.get("driver_saved")
    if saved is None:
        # before driver_saved: a driver other than the system's was picked on purpose; the system's may have been
        # the panel's first entry, so main is proposed instead (drivers.py)
        saved = kind != "system"
    return {"enabled": bool(data.get("enabled")), "pkg": data.get("pkg"),
            "driver": {"kind": kind, "icd": drv.get("icd")}, "driver_saved": bool(saved),
            "xess_latest": bool(data.get("xess_latest", True))}


def driver_only(cfg: Dict) -> bool:
    """XMX off, but a saved default driver other than the system's: the session gets that driver alone."""
    return bool(not cfg["enabled"] and cfg.get("driver_saved") and cfg["driver"]["kind"] != "system")


def save_config(f: Files, cfg: Dict) -> None:
    atomic_write(f.config, json.dumps(cfg, indent=2, sort_keys=True) + "\n", 0o600)


# --- the session's driver ---------------------------------------------------------------------------------------

def package_icd(f: Files, pkg: str, build: str) -> str:
    """An ICD manifest for one of the package's driver builds (lib/mesa-<build>/), kept in the plugin's run/."""
    path = os.path.join(f.run, "intel_icd.%s.json" % build)
    lib = os.path.join(pkg, "lib", "mesa-" + build, "libvulkan_intel.so")
    atomic_write(path, json.dumps({"file_format_version": "1.0.1",
                                   "ICD": {"library_path": lib, "library_arch": "64", "api_version": "1.4.0"}},
                                  indent=4) + "\n")
    return path


def driver_choices(home: str, pkg: Optional[str], system_icd: str = driver.SYSTEM_ICD) -> List[Dict]:
    """The earlier panel's list (the system's driver, Mesa builds in the home folder, the package's unpatched build),
    kept until the panel uses drivers.options; its "supported" looks at the Mesa series only."""
    out = [{"kind": "system", "icd": None, "label": "System driver", "path": system_icd}]
    for p in sorted(glob.glob(os.path.join(home, "*", "share", "vulkan", "icd.d", "intel_icd.x86_64.json"))):
        out.append({"kind": "icd", "icd": p, "label": os.path.basename(p.split("/share/vulkan/")[0]), "path": p})
    if pkg:
        for b in PACKAGE_DRIVERS:
            lib = os.path.join(pkg, "lib", "mesa-" + b, "libvulkan_intel.so")
            if os.path.isfile(lib):
                out.append({"kind": "package", "icd": b, "label": "xess-xmx-linux Mesa " + b, "path": lib})
    for c in out:
        lib = c["path"] if c["path"].endswith(".so") else (driver.read_icd(c["path"])["library"] or "")
        m = driver.mesa_version(lib) if lib and os.path.isfile(lib) else None
        c["mesa"] = m["version"] if m else None
        c["supported"] = bool(m and m["series"] in driver.LAYER_MESA)
    return out


def intel_icds(f: Files, cfg: Dict, pkg: str, system_icd: str) -> List[str]:
    kind = cfg["driver"]["kind"]
    if kind == "icd" and cfg["driver"].get("icd"):
        return [cfg["driver"]["icd"]]
    if kind == "package":
        return [os.path.join(f.run, "intel_icd.%s.json" % cfg["driver"]["icd"])]
    if kind == "stable":
        return [drivers.stable_icd(f.paths)]
    return [system_icd]


def driver_vars(f: Files, cfg: Dict, pkg: str, system_icd: str = driver.SYSTEM_ICD,
                icd_dirs=ICD_DIRS) -> Dict[str, str]:
    """VK_DRIVER_FILES for a driver other than the system's: the chosen Intel driver in place of the system's, every
    other GPU's driver stays in the list."""
    if cfg["driver"]["kind"] == "system":
        return {}
    chosen = intel_icds(f, cfg, pkg, system_icd)
    own32 = [p[:-len("x86_64.json")] + "i686.json" for p in chosen if p.endswith(".x86_64.json")]
    own32 = [p for p in own32 if os.path.isfile(p)]
    others, system32 = [], []
    for d in icd_dirs:
        for j in sorted(glob.glob(os.path.join(d, "*.json"))):
            b = os.path.basename(j)
            if b == "intel_icd.i686.json":
                system32.append(j)
            elif not b.startswith("intel_icd") and "hasvk" not in b:
                others.append(j)
    # 32-bit games need a 32-bit Intel driver too, and a Mesa build in the home folder is usually 64-bit only:
    # without the system's, 32-bit Vulkan fell back to llvmpipe (Steam's GPU bucket "anv_b082;llvmpipe" on
    # 2026-12-29). The loader skips the ICD of the other word size in each process.
    return {"VK_DRIVER_FILES": ":".join(chosen + (own32 or system32[:1]) + others)}


def session_vars(f: Files, cfg: Dict, pkg: str, system_icd: str = driver.SYSTEM_ICD,
                 icd_dirs=ICD_DIRS) -> Dict[str, str]:
    v: Dict[str, str] = {MARK: "xmx"}
    v.update(driver_vars(f, cfg, pkg, system_icd, icd_dirs))
    v["VK_ADD_LAYER_PATH"] = os.path.join(pkg, "layer")
    v["VK_LOADER_LAYERS_ENABLE"] = LAYER
    v["XMX_LAYER_HELPER"] = os.path.join(pkg, "tools", "cm-compile.sh")
    v["XMX_IGC_DIR"] = os.path.join(pkg, "igc")
    v["VKD3D_DISABLE_EXTENSIONS"] = VKD3D_OFF
    v["force_vk_vendor"] = "0"
    v["INTC_ALT_DRIVER_EXTENSIONS_PATH"] = ALT_EXT
    if cfg.get("xess_latest", True):
        # the package's Proton hook gives a game whose XeSS is older than 2.0.2.68 (which Proton keeps off the Intel
        # GPU, so on DP4a) the XeSS SDK's libraries for the run; the plugin's hook skips games with anti-cheat
        v["XESS"] = "latest"
    return v


def env_file_text(v: Dict[str, str], note: str) -> str:
    lines = ["# decky-xess: %s" % note]
    for k, val in v.items():
        if "'" in val or "\n" in val:
            raise ValueError("%s: a value with a quote or line break" % k)
        lines.append("%s='%s'" % (k, val))
    return "\n".join(lines) + "\n"


# --- the check before each Game Mode start ---------------------------------------------------------------------

def check(f: Files, cfg: Dict, system_icd: str = driver.SYSTEM_ICD, sys_drm: str = gpu.SYS_DRM,
          runner: Runner = run, vulkaninfo: bool = True) -> Tuple[bool, str, Dict[str, str]]:
    """(ok, reason, variables): whether XeSS can run on XMX with this configuration in this session."""
    pkg = cfg.get("pkg")
    if os.path.exists(f.force_fail):
        return False, "check forced to fail (%s)" % f.force_fail, {}
    st = package.state(pkg)
    if not st["present"] or st["missing"] or not st["compiler"]:
        return False, "xess-xmx-linux incomplete in %s (missing: %s)" % (
            pkg, ", ".join(st["missing"] or ["the compiler"])), {}
    the_gpu = gpu.intel_gpu(sys_drm)
    ids = package.read_gpu_ids(os.path.join(pkg, "layer", "gpu-ids.txt"))
    _driver_files(f, cfg, pkg)
    icds = intel_icds(f, cfg, pkg, system_icd)
    drv = driver.detect("", {"VK_DRIVER_FILES": ":".join(icds)}, system_icd=system_icd, package_dir=None)
    sup = driver.layer_support(drv, the_gpu, ids)
    if sup["ok"] is not True:
        return False, sup["reason"], {}
    v = session_vars(f, cfg, pkg, system_icd)
    if vulkaninfo:
        env = clean_env(v)
        rc, out = runner(["vulkaninfo", "--summary"], timeout=30, env=env)
        if rc == 127:
            pass   # no vulkaninfo: the file checks above stand
        elif rc != 0:
            return False, "vulkaninfo failed with the driver and the layer (exit %d): %s" % (
                rc, out.strip().splitlines()[-1] if out.strip() else ""), {}
        elif "deviceName" in out and "Intel" not in out:
            return False, "vulkaninfo found no Intel GPU with the driver and the layer", {}
    return True, sup["reason"], v


def _driver_files(f: Files, cfg: Dict, pkg: Optional[str]) -> None:
    """The ICD manifests the plugin keeps for the package's builds."""
    if cfg["driver"]["kind"] == "package":
        package_icd(f, pkg, cfg["driver"]["icd"])
    elif cfg["driver"]["kind"] == "stable":
        drivers.write_stable_icd(f.paths, pkg)


def check_driver(f: Files, cfg: Dict, system_icd: str = driver.SYSTEM_ICD, runner: Runner = run,
                 vulkaninfo: bool = True, icd_dirs=ICD_DIRS) -> Tuple[bool, str, Dict[str, str]]:
    """(ok, reason, variables) for a session with the saved driver and without XMX: the driver loads and finds the
    Intel GPU. No layer, so no Mesa version or GPU list to match."""
    if os.path.exists(f.force_fail):
        return False, "check forced to fail (%s)" % f.force_fail, {}
    pkg = cfg.get("pkg") or package.installed_dir(f.paths)
    _driver_files(f, cfg, pkg)
    icd = intel_icds(f, cfg, pkg, system_icd)[0]
    info = driver.read_icd(icd)
    if not info["exists"]:
        return False, "driver manifest missing: %s" % icd, {}
    if not info["library_exists"]:
        return False, "driver library missing: %s" % info["library"], {}
    if str(info["arch"]) != "64" or driver.elf_machine(info["library"]) == "other":
        return False, "not a 64-bit x86 driver: %s" % info["library"], {}
    v = {MARK: "driver"}
    v.update(driver_vars(f, cfg, pkg, system_icd, icd_dirs))
    if vulkaninfo:
        rc, out = runner(["vulkaninfo", "--summary"], timeout=30, env=clean_env(v))
        if rc == 127:
            pass
        elif rc != 0:
            return False, "vulkaninfo failed with the driver (exit %d): %s" % (
                rc, out.strip().splitlines()[-1] if out.strip() else ""), {}
        elif "deviceName" in out and "Intel" not in out:
            return False, "vulkaninfo found no Intel GPU with the driver", {}
    mesa = driver.mesa_version(info["library"])
    return True, "driver: %s%s" % (icd, " (Mesa %s)" % mesa["version"] if mesa else ""), v


@locked
def run_check(f: Files, system_icd: str = driver.SYSTEM_ICD, sys_drm: str = gpu.SYS_DRM,
              runner: Runner = run) -> Dict:
    """What ExecStartPre runs: the session's environment file and the status. Never fails the session."""
    return _run_check(f, system_icd, sys_drm, runner)


def _run_check(f: Files, system_icd: str, sys_drm: str, runner: Runner) -> Dict:
    try:
        os.unlink(f.session_env)
    except FileNotFoundError:
        pass
    cfg = load_config(f)
    os.makedirs(f.run, exist_ok=True)
    if driver_only(cfg):
        try:
            ok, reason, v = check_driver(f, cfg, system_icd, runner)
        except Exception as e:   # as below: Game Mode starts on the system's driver
            ok, reason, v = False, "check failed: %s" % e, {}
        if ok:
            atomic_write(f.session_env, env_file_text(v, "XMX off; the Intel driver chosen for every game"))
        else:
            atomic_write(f.session_env, "# decky-xess: XMX off; the chosen driver did not pass its check, the "
                                        "system's is used: %s\n" % reason.replace("\n", " "))
        status = {"ok": ok, "enabled": False, "driver_only": True, "reason": reason, "time": time.time(), "vars": v}
    elif not cfg["enabled"]:
        atomic_write(f.session_env, "# decky-xess: global XMX mode off\n")
        status = {"ok": None, "enabled": False, "reason": "off", "time": time.time()}
    else:
        try:
            ok, reason, v = check(f, cfg, system_icd, sys_drm, runner)
        except Exception as e:   # a bug here must not keep Game Mode from starting
            ok, reason, v = False, "check failed: %s" % e, {}
        if ok:
            atomic_write(f.session_env, env_file_text(v, "XeSS on XMX for every game of this session"))
        else:
            atomic_write(f.session_env, "# decky-xess: XMX OFF for this session: %s\n" % reason.replace("\n", " "))
        status = {"ok": ok, "enabled": True, "reason": reason, "time": time.time(), "vars": v}
    atomic_write(f.status, json.dumps(status, indent=2) + "\n")
    return status


def read_status(f: Files) -> Optional[Dict]:
    try:
        with open(f.status, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# --- the shim everywhere -----------------------------------------------------------------------------------------

def shim_all(steam_root: str, pkg: str, m: installer.Manifest) -> Dict:
    """The shim and hook in every Proton, the shim in every prefix that is set up (one being made is skipped)."""
    res = {"protons": 0, "prefixes": 0, "waiting": [], "notes": []}
    for p in steam.protons(steam_root):
        try:
            res["notes"] += installer.shim_proton(p, pkg, m, scope=SCOPE)
            res["protons"] += 1
        except (installer.SetupError, OSError) as e:
            res["notes"].append("%s: %s" % (p, e))
    for lib in steam.library_paths(steam_root):
        for cd in sorted(glob.glob(os.path.join(lib, "steamapps", "compatdata", "*"))):
            if not os.path.isdir(os.path.join(cd, "pfx")):
                continue
            if not shims.filerepositories(cd):
                res["waiting"].append(cd)
                continue
            try:
                res["notes"] += installer.shim_prefix(cd, pkg, m, scope=SCOPE)
                res["prefixes"] += 1
            except (installer.SetupError, OSError) as e:
                res["notes"].append("%s: %s" % (cd, e))
    return res


def reshim(f: Files, steam_root: str, wait: float = 0, sleep=time.sleep) -> Dict:
    """The watcher's pass: again every 5 s for up to wait seconds while a prefix is still being made."""
    deadline = time.time() + wait
    while True:
        with state_lock(f.paths):
            cfg = load_config(f)
            if not cfg["enabled"] or not cfg.get("pkg"):
                return {"skipped": "global mode off"}
            res = shim_all(steam_root, cfg["pkg"], installer.Manifest(f.paths.manifest))
        if not res["waiting"] or time.time() >= deadline:
            return res
        sleep(5)


# --- units and the command the units run -------------------------------------------------------------------------

def wrapper_games(paths: Paths, steam_root: Optional[str]) -> List[Dict]:
    """Steam's saved options can lag the client. Include pending edits and label the evidence."""
    saved = set()
    if steam_root:
        for p in glob.glob(os.path.join(steam_root, "userdata", "*", "config", "localconfig.vdf")):
            apps = vdf.get(vdf.load_file(p), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
            if isinstance(apps, dict):
                for key, app in apps.items():
                    if key.isdigit() and launchopts.has_wrapper(str(vdf.get(app, "LaunchOptions") or "")):
                        saved.add(int(key))
    names = {g["appid"]: g["name"] for g in steam.scan_games(steam_root)} if steam_root else {}
    out = []
    for appid in sorted(saved.union(state.game_ids(paths))):
        st = state.load_game(paths, appid)
        if appid in saved or st.get("options") or os.path.isfile(state.conf_path(paths, appid)):
            out.append({"appid": appid, "name": names.get(appid) or st.get("name") or str(appid),
                        "source": "Steam" if appid in saved else "plugin record; check Steam"})
    return out


def cli_text(lib: str) -> str:
    return '''#!/usr/bin/python3
# decky-xess-global: the decky-xess plugin's global XMX mode outside Decky (run by its systemd user units).
#   check            write the Game Mode session's environment file (ExecStartPre of gamescope-session-plus@)
#   reshim [SECONDS] put the shim into new or updated Protons and new prefixes (decky-xess-shim.service)
#   status           print the last check's result
#   status --games   list games to check for the launch wrapper
#   off              switch the global mode off (for SSH: then restart Game Mode)
#   overlay APPID PID  keep the game's upscaler line current while PID lives (started by decky-xess-run)
#   anticheat DIR    refuse game-folder changes unless the scan completed without known markers
import os, sys, json
sys.path.insert(0, %r)
from decky_xess import globalmode, package, steam
home = os.path.expanduser("~")
paths = package.Paths(home, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
f = globalmode.Files(paths)
cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
if cmd == "check":
    s = globalmode.run_check(f)
    print("decky-xess: XMX %%s: %%s" %% ("on" if s.get("ok") else "OFF", s.get("reason")), file=sys.stderr)
elif cmd == "reshim":
    root = steam.find_steam_root(home)
    if root:
        print(json.dumps(globalmode.reshim(f, root, float(sys.argv[2]) if len(sys.argv) > 2 else 0)))
elif cmd == "off":
    result = globalmode.disable(f, steam.find_steam_root(home))
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["ok"] else 1)
elif cmd == "status" and "--games" in sys.argv:
    print(json.dumps(globalmode.wrapper_games(paths, steam.find_steam_root(home)), indent=2))
elif cmd == "anticheat":
    from decky_xess import gamefiles
    found = gamefiles.anticheat(sys.argv[2])
    if found:
        sys.exit(", ".join(sorted(found)))
    print("clear")
elif cmd == "overlay":
    from decky_xess import overlay
    overlay.run_updater(paths, int(sys.argv[2]), int(sys.argv[3]), steam.find_steam_root(home),
                        start=float(sys.argv[4].replace(",", ".")) if len(sys.argv) > 4 else None,
                        fg=sys.argv[5] if len(sys.argv) > 5 else None)
else:
    print(json.dumps(globalmode.read_status(f), indent=2))
''' % lib


def _unit_path(p: str) -> str:
    return p.replace("%", "%%")


def _lib_contents(folder):
    """Compare the installed source, not Python's generated files or the zip's timestamps."""
    files = {}
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            if not name.endswith(".pyc"):
                path = os.path.join(root, name)
                files[os.path.relpath(path, folder)] = sha256_file(path)
    return files


def install_cli(f: Files, src_lib: str) -> bool:
    """The plugin's Python code and decky-xess-global, where units and the launch wrapper run them without Decky."""
    dest = os.path.join(f.lib, "decky_xess")
    tmp, old = dest + ".new", dest + ".old"
    if not os.path.exists(dest) and os.path.isdir(old):
        os.replace(old, dest)
    if os.path.isdir(dest) and _lib_contents(src_lib) == _lib_contents(dest):
        return write_if_changed(f.cli, cli_text(f.lib), 0o755, check_mode=True)
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src_lib, tmp, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if os.path.isdir(dest):
        shutil.rmtree(old, ignore_errors=True)
        os.replace(dest, old)
    try:
        os.replace(tmp, dest)
    except OSError:
        if os.path.isdir(old):
            os.replace(old, dest)
        raise
    shutil.rmtree(old, ignore_errors=True)
    write_if_changed(f.cli, cli_text(f.lib), 0o755, check_mode=True)
    return True


def dropin_text(f: Files) -> str:
    return "\n".join([
        "# decky-xess: XeSS on XMX for every game of Game Mode. The check writes the environment file at each start",
        "# (empty when XMX cannot work, so Game Mode starts as without the plugin). Remove this file and run",
        "# systemctl --user daemon-reload to switch it off, or: %s off" % f.cli,
        "[Service]",
        "ExecStartPre=-/usr/bin/python3 \"%s\" check" % _unit_path(f.cli),
        "EnvironmentFile=-%s" % _unit_path(f.session_env),
        "",
    ])


def install_dropin(f: Files, src_lib: Optional[str] = None) -> bool:
    """The session's drop-in alone: a default driver without XMX needs no Proton watcher."""
    if src_lib:
        install_cli(f, src_lib)
    return write_if_changed(f.dropin, dropin_text(f), 0o600)


def install_units(f: Files, steam_root: str, src_lib: Optional[str] = None, *, existing_only=False) -> int:
    if src_lib:
        install_cli(f, src_lib)
    cli = _unit_path(f.cli)
    dropin = dropin_text(f)
    watch = []
    for p in steam.protons(steam_root):
        dll = os.path.join(p, shims.PROTON_IGDEXT)
        if os.path.isfile(dll):
            watch.append("PathChanged=" + _unit_path(dll))
    for lib in steam.library_paths(steam_root):
        for sub in ("compatdata", "common"):
            d = os.path.join(lib, "steamapps", sub)
            if os.path.isdir(d):
                watch.append("PathModified=" + _unit_path(d))
    ctd = os.path.join(steam_root, "compatibilitytools.d")
    if os.path.isdir(ctd):
        watch.append("PathModified=" + _unit_path(ctd))
    path_unit = "\n".join(
        ["[Unit]", "Description=decky-xess: the XeSS shim for updated Protons and new prefixes", "[Path]"] + watch +
        ["TriggerLimitIntervalSec=10", "TriggerLimitBurst=20", "[Install]", "WantedBy=default.target", ""])
    service_unit = "\n".join([
        "[Unit]", "Description=decky-xess: put the XeSS shim into Protons and prefixes",
        "ConditionPathExists=%s" % _unit_path(f.cli), "[Service]", "Type=oneshot",
        "ExecStart=/usr/bin/python3 \"%s\" reshim 90" % cli, ""])
    units = ((f.dropin, dropin, 0o600), (f.path_unit, path_unit, 0o644), (f.service_unit, service_unit, 0o644))
    return sum(write_if_changed(path, text, mode) for path, text, mode in units
               if not existing_only or os.path.isfile(path))


def remove_units(f: Files, keep_dropin: bool = False) -> List[str]:
    gone = []
    # decky-xess-global and the code stay: the upscaler overlay of single games uses them too (remove_package)
    for p in (() if keep_dropin else (f.dropin,)) + (f.path_unit, f.service_unit):
        if os.path.exists(p):
            os.unlink(p)
            gone.append(p)
    try:
        os.rmdir(f.dropin_dir)
    except OSError:
        pass
    return gone


def user_env() -> Dict[str, str]:
    """systemctl --user from Decky's backend: the user's runtime folder and bus."""
    uid = os.getuid()
    extra = {}
    if not os.environ.get("XDG_RUNTIME_DIR"):
        extra["XDG_RUNTIME_DIR"] = "/run/user/%d" % uid
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        extra["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % uid
    return clean_env(extra)


def systemctl(runner: Runner, *args: str) -> Tuple[int, str]:
    return runner(["systemctl", "--user"] + list(args), timeout=60, env=user_env())


# --- switching on and off -----------------------------------------------------------------------------------------

def _system_step(runner, *args):
    rc, out = systemctl(runner, *args)
    return {"step": "systemctl --user " + " ".join(args), "ok": rc == 0,
            "detail": out.strip()[-300:] or ("exit %d" % rc if rc else "ok")}


def _outcome(steps, status, **extra):
    steps.append({"step": "session check", "ok": status["ok"] is not False, "detail": status["reason"]})
    log = ["%s: %s" % (s["step"], s["detail"]) for s in steps]
    errors = [line for s, line in zip(steps, log) if not s["ok"]]
    result = dict(extra, ok=not errors, steps=steps, status=status, log=log, restart_needed=True)
    if errors:
        result["error"] = "; ".join(errors)
    return result


def enable(f: Files, steam_root: str, pkg: str, choice: Dict, src_lib: str, runner: Runner = run,
           system_icd: str = driver.SYSTEM_ICD, sys_drm: str = gpu.SYS_DRM) -> Dict:
    """choice: {"kind", "icd"} of the session driver (with "saved": whether the player chose it), or without
    "kind" to keep the saved one."""
    old = load_config(f)
    if choice.get("kind"):
        drv = {"kind": choice["kind"], "icd": choice.get("icd")}
        saved = bool(choice.get("saved", old["driver_saved"] or drv["kind"] != "system"))
    else:
        drv, saved = old["driver"], old["driver_saved"]
    cfg = {"enabled": True, "pkg": pkg, "driver": drv, "driver_saved": saved,
           "xess_latest": bool(choice.get("xess_latest", True))}
    ok, reason, _v = check(f, cfg, system_icd, sys_drm, runner)
    if not ok:
        raise installer.SetupError("XMX would not work this way: " + reason)
    with state_lock(f.paths):
        res = shim_all(steam_root, pkg, installer.Manifest(f.paths.manifest))
        save_config(f, cfg)
        install_units(f, steam_root, src_lib)
        status = _run_check(f, system_icd, sys_drm, runner)
    steps = [_system_step(runner, "daemon-reload"), _system_step(runner, "enable", "--now", "decky-xess-shim.path")]
    return _outcome(steps, status, shim=res)


def _shared_shims(paths):
    """Per-game XMX may have reused the global shim instead of writing another copy."""
    keep = []
    for appid in state.game_ids(paths):
        st = state.load_game(paths, appid)
        if st["settings"]["xmx"]:
            if not st.get("proton_dir") or not st.get("compatdata"):
                return ("",)  # older records: keep shared shims until package removal
            keep.extend([st["proton_dir"] + os.sep, st["compatdata"] + os.sep])
    return tuple(keep)


def disable(f: Files, steam_root: Optional[str], runner: Runner = run, before_off=None,
            forget_driver: bool = False) -> Dict:
    """XMX off for every game. A saved default driver stays for the session (driver_only) unless forget_driver
    (removing everything)."""
    with state_lock(f.paths):
        if before_off:
            before_off()
        m = installer.Manifest(f.paths.manifest)
        keep = _shared_shims(f.paths)
        cfg = load_config(f)
        cfg["enabled"] = False
        if forget_driver:
            cfg.update(driver={"kind": "system", "icd": None}, driver_saved=False)
        save_config(f, cfg)
        status = _run_check(f, driver.SYSTEM_ICD, gpu.SYS_DRM, runner)
        notes = installer.undo(m, SCOPE, match=lambda a: not a["path"].startswith(keep))
    # The service can itself be waiting for the lock. Its next pass will see enabled=False.
    steps = [_system_step(runner, "disable", "--now", "decky-xess-shim.path"),
             _system_step(runner, "stop", "decky-xess-shim.service")]
    with state_lock(f.paths):
        now = load_config(f)
        if now["enabled"]:
            raise installer.SetupError("Global mode was switched on again; check the watcher")
        if all(s["ok"] for s in steps):
            notes += ["removed " + p for p in remove_units(f, keep_dropin=driver_only(now))]
    steps.append(_system_step(runner, "daemon-reload"))
    return _outcome(steps, status, shim={"notes": notes})


def set_driver(f: Files, steam_root: Optional[str], pkg: str, drv: Dict, src_lib: str, runner: Runner = run,
               system_icd: str = driver.SYSTEM_ICD, sys_drm: str = gpu.SYS_DRM,
               steam_env: Optional[Dict[str, str]] = None) -> Dict:
    """The default driver for every game, from the next start of Game Mode: checked like that start's check first
    (with the layer while XMX is on, the driver alone while it is off), and only then saved; a failing check
    leaves the working configuration as it was."""
    old = load_config(f)
    new = dict(old, driver=dict(drv), driver_saved=True, pkg=old["pkg"] or pkg)
    if new["enabled"]:
        ok, reason, _v = check(f, new, system_icd, sys_drm, runner)
        if not ok:
            raise installer.SetupError("XMX would not work with this driver: " + reason)
    elif driver_only(new):
        ok, reason, _v = check_driver(f, new, system_icd, runner)
        if not ok:
            raise installer.SetupError("Game Mode would not start with this driver: " + reason)
    steps = []
    with state_lock(f.paths):
        if load_config(f) != old:
            raise installer.SetupError("The XMX settings changed meanwhile; try again")
        save_config(f, new)
        if new["enabled"] or driver_only(new):
            changed = install_dropin(f, src_lib)
        else:
            changed = bool(remove_units(f))
        status = _run_check(f, system_icd, sys_drm, runner)
    if changed:
        steps.append(_system_step(runner, "daemon-reload"))
    res = _outcome(steps, status)
    if steam_env is None:
        res["restart_needed"] = drivers_differ(old, new)
    else:
        res["restart_needed"] = bool(driver_restart_needed(f, new, steam_env))
    return res


def drivers_differ(a: Dict, b: Dict) -> bool:
    return (a["driver"]["kind"], a["driver"].get("icd")) != (b["driver"]["kind"], b["driver"].get("icd"))


def restart_game_mode(runner: Runner = run) -> Tuple[int, str]:
    return systemctl(runner, "restart", "gamescope-session-plus@ogui-steam.service")


def status(f: Files, steam_env: Optional[Dict[str, str]]) -> Dict:
    cfg = load_config(f)
    st = read_status(f)
    active = bool(steam_env and LAYER in steam_env.get("VK_LOADER_LAYERS_ENABLE", ""))
    restart = cfg["enabled"] != active
    if active and cfg["enabled"]:
        want = session_vars(f, cfg, cfg["pkg"] or package.installed_dir(f.paths))
        restart = steam_env.get("VK_ADD_LAYER_PATH") != want["VK_ADD_LAYER_PATH"]
    drv = bool(driver_restart_needed(f, cfg, steam_env))
    return {"config": cfg, "check": st, "active": active,
            "installed": os.path.isfile(f.dropin), "driver_only": driver_only(cfg),
            "restart_needed": restart or drv, "driver_restart_needed": drv}


def wanted_driver_files(f: Files, cfg: Dict) -> Optional[str]:
    """The VK_DRIVER_FILES the plugin's session environment gives Game Mode with this configuration."""
    if not (cfg["enabled"] or driver_only(cfg)):
        return None
    return driver_vars(f, cfg, cfg["pkg"] or package.installed_dir(f.paths)).get("VK_DRIVER_FILES")


def driver_restart_needed(f: Files, cfg: Dict, steam_env: Optional[Dict[str, str]]) -> Optional[bool]:
    """Whether Steam runs with another driver than the saved configuration gives it (None: Steam's environment
    unknown). A start whose check failed with this configuration is not waiting for a restart: it fell back."""
    if steam_env is None:
        return None
    want = wanted_driver_files(f, cfg)
    actual = steam_env.get("VK_DRIVER_FILES") or steam_env.get("VK_ICD_FILENAMES") or None
    if actual == want:
        return False
    st = read_status(f) or {}
    if want is None and not steam_env.get(MARK) and (st.get("vars") or {}).get("VK_DRIVER_FILES") != actual:
        return False   # a driver list of someone else's (environment.d, the package's own install)
    if st.get("ok") is False and (st.get("time") or 0) >= (mtime(f.config) or 0):
        return False
    return True
