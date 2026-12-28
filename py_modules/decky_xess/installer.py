"""Setting up xess-xmx-linux the plugin's way, and undoing it.

The package: the pinned release archive (checked against its sha256), unpacked under the plugin's folder; its
own tools/get-igc.sh and tools/get-xess.sh fetch the compiler and the XeSS SDK (pinned by sha256 in them).
Steam's folders: only the Proton and the prefix of a game the user switches on, in the places and with the
file conventions of the package's install.sh (originals kept as <file>.stock, a driver store folder made here
marked with .made-by-xess-xmx), so its uninstall.sh would undo them too. Every change goes into a manifest
(installed.json) with the digest of what was written; undo puts back only files that are still as written."""

import json
import os
import shutil
import ssl
import stat
import time
import urllib.request
import zipfile
from typing import Callable, Dict, List, Optional, Tuple

from . import package, shims, steam
from .package import FAUX_MARK, PACKAGE, Paths, state as package_state
from .sysutil import atomic_write, file_contains, run, sha256_file, write_if_changed

Runner = Callable[..., Tuple[int, str]]
Fetcher = Callable[[str, str, int], None]


class SetupError(RuntimeError):
    pass


# --- download and unpack ---------------------------------------------------------------------------------------

def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # Decky Loader ships it; a plain Python may not
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def http_fetch(url: str, path: str, max_size: int, received=None) -> None:
    """url to path, at most max_size bytes; curl when Python's TLS setup cannot verify the server."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "decky-xess"})
        with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as r, open(path, "wb") as f:
            n = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                n += len(chunk)
                if n > max_size:
                    raise SetupError("download larger than expected (%d bytes)" % max_size)
                f.write(chunk)
                if received:
                    received(n)
        return
    except SetupError:
        raise
    except Exception as e:
        first = e
    rc, out = run(["curl", "-fsSL", "--retry", "2", "--max-filesize", str(max_size), "-o", path, url], timeout=900)
    if rc != 0:
        raise SetupError("download failed: %s; curl: %s" % (first, out.strip()[-300:]))


def download(spec: Dict, dest_dir: str, fetch: Optional[Fetcher] = None, progress=None) -> str:
    """The release archive in dest_dir, checked against the pinned size and sha256 (a copy there with the right
    digest is used again). A wrong digest leaves nothing behind."""
    os.makedirs(dest_dir, exist_ok=True)
    final = os.path.join(dest_dir, os.path.basename(spec["url"]))
    if os.path.isfile(final) and sha256_file(final) == spec["sha256"]:
        return final
    part = final + ".part"
    total = spec["size"]

    def received(n):
        if progress and n < total:
            progress(n, total)

    try:
        received(0)
        if fetch:
            fetch(spec["url"], part, total + (1 << 20))
        else:
            http_fetch(spec["url"], part, total + (1 << 20), received)
        size = os.path.getsize(part)
        digest = sha256_file(part)
        if size != spec["size"] or digest != spec["sha256"]:
            raise SetupError("%s: sha256 %s (%d bytes), pinned %s (%d bytes); nothing was installed"
                             % (os.path.basename(final), digest, size, spec["sha256"], spec["size"]))
        os.replace(part, final)
        if progress:
            progress(total, total)
    finally:
        if os.path.exists(part):
            os.unlink(part)
    return final


def extract(archive: str, spec: Dict, staging: str, want: Optional[Callable[[str], bool]] = None) -> str:
    """The archive's files (want: only those whose path below the release folder it accepts) in a fresh staging
    folder; returns the release folder there. Links and paths out of the release folder are refused."""
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    prefix = spec["top"] + "/"
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            name = info.filename
            if not name.startswith(prefix) or name.startswith("/") or "\\" in name:
                raise SetupError("unexpected path in the archive: %r" % name)
            parts = name.split("/")
            if any(p in ("..", ".") for p in parts):
                raise SetupError("unexpected path in the archive: %r" % name)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise SetupError("link in the archive: %r" % name)
            if want and not want(name[len(prefix):]):
                continue
            dest = os.path.join(staging, *[p for p in parts if p])
            if name.endswith("/"):
                os.makedirs(dest, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(dest, 0o755 if mode & 0o111 else 0o644)
    top = os.path.join(staging, spec["top"])
    os.makedirs(top, exist_ok=True)
    return top


def unpack(archive: str, spec: Dict, pkg_root: str) -> str:
    """Keep a complete copy; repair missing files without losing separately fetched components."""
    target = os.path.join(pkg_root, spec["top"])
    if not package_state(target)["missing"]:
        return target
    staging = os.path.join(pkg_root, ".staging-" + spec["top"])
    try:
        top = extract(archive, spec, staging)
        missing = package_state(top)["missing"]
        if missing:
            raise SetupError("%s missing in the archive" % ", ".join(missing))
        if os.path.isdir(target):
            for root, _, files in os.walk(top):
                dest = os.path.normpath(os.path.join(target, os.path.relpath(root, top)))
                if os.path.islink(dest):
                    raise SetupError("unexpected link in the package: %s" % dest)
                os.makedirs(dest, exist_ok=True)
                for name in files:
                    path = os.path.join(dest, name)
                    if not os.path.exists(path):
                        os.replace(os.path.join(root, name), path)
        else:
            os.replace(top, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return target


def fetch_components(pkg_dir: str, runner: Runner = run, progress=None) -> List[str]:
    """The compiler (tools/get-igc.sh) and the XeSS SDK (tools/get-xess.sh), each run only when missing."""
    done = []
    steps = (
        ("tools/get-igc.sh", "Intel's graphics compiler", lambda: package_state(pkg_dir)["compiler"]),
        ("tools/get-xess.sh", "XeSS SDK", lambda: bool(package_state(pkg_dir)["xess_sdk"])),
    )
    for script, stage, ready in steps:
        if ready():
            continue
        if progress:
            progress(stage)
        rc, out = runner(["bash", os.path.join(pkg_dir, script), pkg_dir], timeout=1800)
        if rc != 0 or not ready():
            raise SetupError("%s failed (exit %d): %s" % (script, rc, out.strip()[-400:]))
        done.append(script)
    return done


def fetch_ffx(pkg_dir: str, runner: Runner = run, progress=None) -> List[str]:
    """AMD's FidelityFX loader and providers (the package's tools/get-ffx.sh, pinned by sha256 there), which a game
    with FSR 3.1.0 to 3.1.3 in one amd_fidelityfx_dx12.dll needs for FSR=xess; run only when missing."""
    loader = os.path.join(pkg_dir, "ffx", "amd_fidelityfx_loader_dx12.dll")
    if os.path.isfile(loader):
        return []
    script = os.path.join(pkg_dir, "tools", "get-ffx.sh")
    if not os.path.isfile(script):
        raise SetupError("this xess-xmx-linux has no tools/get-ffx.sh")
    if progress:
        progress("AMD FidelityFX loader")
    rc, out = runner(["bash", script, pkg_dir], timeout=600)
    if rc != 0 or not os.path.isfile(loader):
        raise SetupError("tools/get-ffx.sh failed (exit %d): %s" % (rc, out.strip()[-400:]))
    return ["AMD's FidelityFX loader (FSR SDK 2.4.0) fetched into %s" % os.path.dirname(loader)]


def install_wrapper(src: str, paths: Paths) -> bool:
    with open(src, "rb") as f:
        return write_if_changed(paths.wrapper, f.read(), 0o755, check_mode=True)


# (folder, the package's script that fetches it, a file that shows it is complete)
COMPONENTS = (("igc", "tools/get-igc.sh", None), ("xess", "tools/get-xess.sh", "xess/VERSION"),
              ("ffx", "tools/get-ffx.sh", "ffx/amd_fidelityfx_loader_dx12.dll"))


def _component_ready(pkg: str, folder: str, mark: Optional[str]) -> bool:
    if mark:
        return os.path.isfile(os.path.join(pkg, mark))
    return package_state(pkg)["compiler"]


def _link_or_copy(src: str, dst: str) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def reuse_components(pkg: str, others: List[str]) -> List[str]:
    """The compiler, the XeSS SDK and AMD's loader of an older release, when the new one's script would fetch the very
    same (the script is the same file): linked into the new folder, nothing downloaded again."""
    notes = []
    for folder, script, mark in COMPONENTS:
        dest = os.path.join(pkg, folder)
        if os.path.lexists(dest) or not os.path.isfile(os.path.join(pkg, script)):
            continue
        for old in reversed(others):
            src = os.path.join(old, folder)
            if not os.path.isdir(src) or not _component_ready(old, folder, mark) or \
                    not os.path.isfile(os.path.join(old, script)) or \
                    sha256_file(os.path.join(old, script)) != sha256_file(os.path.join(pkg, script)):
                continue
            if any(os.path.isabs(os.readlink(os.path.join(r, n)))
                   for r, ds, fs in os.walk(src) for n in ds + fs if os.path.islink(os.path.join(r, n))):
                continue   # a link out of the old folder would break when it goes
            tmp = dest + ".decky-xess-new"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                shutil.copytree(src, tmp, symlinks=True, copy_function=_link_or_copy)
                os.replace(tmp, dest)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            notes.append("%s from %s" % (folder, os.path.basename(old)))
            break
    return notes


SPIRV = ("libSPIRV-Tools.so", "libSPIRV-Tools-shared.so")


def prepare_drivers(pkg: str, lib_dirs=("/usr/lib64", "/usr/lib/x86_64-linux-gnu", "/usr/lib")) -> List[str]:
    """lib/deps/libSPIRV-Tools.so, which the package's drivers need (RUNPATH $ORIGIN/../deps) where Steam's runtime
    has none: the system's, else the archive's own build in lib/bundled (what the package's session-check.sh does)."""
    lib = os.path.join(pkg, "lib")
    dest = os.path.join(lib, "deps", "libSPIRV-Tools.so")
    if not os.path.isdir(lib) or os.path.isfile(dest):
        return []
    for src in [os.path.join(d, n) for d in lib_dirs for n in SPIRV] + [os.path.join(lib, "bundled", SPIRV[0])]:
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".decky-xess-new"
            shutil.copyfile(src, tmp)
            os.chmod(tmp, 0o755)
            os.replace(tmp, dest)
            return ["lib/deps/libSPIRV-Tools.so from " + src]
    return []


def setup_package(paths: Paths, wrapper_src: str, spec: Dict = PACKAGE, fetch: Optional[Fetcher] = None,
                  runner: Runner = run, progress=None, lib_dirs=None) -> Dict:
    """The pinned release in a folder of its own (an older one stays where it is: games and Game Mode use it until
    they are moved over, see games.switch_package)."""
    archive = download(spec, paths.downloads, fetch,
                       lambda done, total: progress and progress("Downloading xess-xmx-linux", done, total))
    if progress:
        progress("Unpacking xess-xmx-linux")
    pkg = unpack(archive, spec, paths.pkg_root)
    others = [d for d in package.installed(paths) if os.path.realpath(d) != os.path.realpath(pkg)]
    reused = reuse_components(pkg, others)
    fetched = fetch_components(pkg, runner, progress)
    prepared = prepare_drivers(pkg, **({"lib_dirs": lib_dirs} if lib_dirs is not None else {}))
    install_wrapper(wrapper_src, paths)
    st = package_state(pkg)
    if not st["ready"]:
        raise SetupError("package incomplete: missing %s" % ", ".join(st["missing"] or ["compiler or SDK"]))
    return {"dir": pkg, "fetched": fetched, "reused": reused, "prepared": prepared, "state": st}


# --- one part of the package again (Installed's Repair): staged, checked, then put in place ------------------------

SCRIPTS = {"igc": "tools/get-igc.sh", "sdk": "tools/get-xess.sh", "ffx": "tools/get-ffx.sh"}
STAGES = {"igc": "Intel's graphics compiler", "sdk": "XeSS SDK", "ffx": "AMD FidelityFX loader"}


def swap_dir(new: str, dest: str) -> None:
    """dest becomes the folder new: two renames, the old folder deleted only once the new one is in place."""
    old = dest + ".decky-xess-old"
    shutil.rmtree(old, ignore_errors=True)
    if os.path.lexists(dest):
        os.replace(dest, old)
    try:
        os.replace(new, dest)
    except OSError:
        if os.path.lexists(old):
            os.replace(old, dest)
        raise
    shutil.rmtree(old, ignore_errors=True)


def _inside(path: str, root: str) -> bool:
    real = os.path.realpath(root)
    return os.path.commonpath([os.path.realpath(path), real]) == real


def _download_stage(progress):
    return lambda done, total: progress and progress("Downloading xess-xmx-linux", done, total)


def repair_core(paths: Paths, spec: Dict = PACKAGE, fetch: Optional[Fetcher] = None, progress=None,
                lib_dirs=None) -> List[str]:
    """The installed release's own files again from its verified archive: each one that is missing or differs (the
    bridge is a part of its own; the fetched parts and the plugin's lib/deps stay). Returns what was put back."""
    pkg = paths.pkg_dir(spec)
    if not os.path.isfile(os.path.join(pkg, "xmx-stock.sh")):
        raise SetupError("xess-xmx-linux %s is not installed" % spec["version"])
    archive = download(spec, paths.downloads, fetch, _download_stage(progress))
    staging = os.path.join(paths.pkg_root, ".repair-" + spec["top"])
    restored = []
    try:
        top = extract(archive, spec, staging, want=lambda rel: not rel.startswith(package.BRIDGE_DIR + "/"))
        if package_state(top)["missing"]:
            raise SetupError("%s missing in the archive" % ", ".join(package_state(top)["missing"]))
        for root, _dirs, files in os.walk(top):
            for name in sorted(files):
                src = os.path.join(root, name)
                rel = os.path.relpath(src, top)
                dest = os.path.join(pkg, rel)
                parent = os.path.dirname(dest)
                if os.path.islink(dest) or (os.path.exists(parent) and not _inside(parent, pkg)):
                    raise SetupError("unexpected link in the package: %s" % dest)
                mode = os.stat(src).st_mode & 0o777
                if os.path.isfile(dest) and sha256_file(dest) == sha256_file(src):
                    if os.stat(dest).st_mode & 0o777 != mode:
                        os.chmod(dest, mode)
                        restored.append(rel)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                os.replace(src, dest)
                restored.append(rel)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    restored = sorted(restored) + prepare_drivers(pkg, **({"lib_dirs": lib_dirs} if lib_dirs is not None else {}))
    missing = package_state(pkg)["missing"]
    if missing:
        raise SetupError("xess-xmx-linux still incomplete: missing %s" % ", ".join(missing))
    return restored


def repair_fetched(pkg: str, part: str, runner: Runner = run, progress=None) -> List[str]:
    """The compiler, the XeSS SDK or AMD's loader again with the package's own script (it checks its downloads'
    sha256), into a staging folder first: the installed copy is replaced only by a complete one."""
    folder, script = package.FETCHED_DIRS[part], SCRIPTS[part]
    if not os.path.isfile(os.path.join(pkg, script)):
        raise SetupError("this xess-xmx-linux has no %s" % script)
    staging = os.path.join(pkg, ".repair-" + folder)
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    try:
        if progress:
            progress(STAGES[part])
        rc, out = runner(["bash", os.path.join(pkg, script), staging], timeout=1800)
        missing = package.fetched_missing(staging, part)
        if rc != 0 or missing:
            raise SetupError("%s failed (exit %d)%s: %s; nothing changed" % (
                script, rc, "; missing " + ", ".join(missing) if rc == 0 else "", out.strip()[-400:]))
        swap_dir(os.path.join(staging, folder), os.path.join(pkg, folder))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return [folder + "/"]


def repair_bridge(paths: Paths, spec: Dict = PACKAGE, fetch: Optional[Fetcher] = None, progress=None) -> List[str]:
    """The package's DirectX 11 bridge (dx11bridge/) again from its verified archive. Games keep their own copies."""
    pkg = paths.pkg_dir(spec)
    if not os.path.isfile(os.path.join(pkg, "xmx-stock.sh")):
        raise SetupError("xess-xmx-linux %s is not installed" % spec["version"])
    archive = download(spec, paths.downloads, fetch, _download_stage(progress))
    staging = os.path.join(paths.pkg_root, ".repair-bridge")
    try:
        top = extract(archive, spec, staging, want=lambda rel: rel.startswith(package.BRIDGE_DIR + "/"))
        if not os.path.isfile(os.path.join(top, package.BRIDGE_DIR, "libxess_dx11.dll")):
            raise SetupError("xess-xmx-linux %s has no DirectX 11 bridge; nothing changed" % spec["version"])
        swap_dir(os.path.join(top, package.BRIDGE_DIR), os.path.join(pkg, package.BRIDGE_DIR))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return [package.BRIDGE_DIR + "/libxess_dx11.dll"]


# --- the manifest of changes in Steam's folders ----------------------------------------------------------------

class Manifest:
    def __init__(self, path: str):
        self.path = path
        self.actions = self._read()

    def _read(self) -> List[Dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("actions"), list):
                raise ValueError("invalid manifest format")
            for a in data["actions"]:
                if not isinstance(a, dict) or a.get("kind") not in ("replace", "create", "mkdir", "hook") or \
                        not all(isinstance(a.get(k), str) and a[k] for k in ("path", "scope")):
                    raise ValueError("invalid action")
            return data["actions"]
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            raise SetupError("Cannot read %s (%s). Check installed.json.bak before continuing." % (self.path, e))

    def save(self) -> None:
        previous = self._read() if os.path.lexists(self.path) else self.actions
        for path, actions in ((self.path + ".bak", previous), (self.path, self.actions)):
            atomic_write(path, json.dumps({"version": 1, "actions": actions}, indent=2) + "\n", 0o600)

    def add(self, action: Dict) -> None:
        action = dict(action, time=time.time())
        self.actions = [a for a in self.actions if not (a["path"] == action["path"] and a["kind"] == action["kind"])]
        self.actions.append(action)
        self.save()

    def scoped(self, scope: Optional[str] = None) -> List[Dict]:
        return [a for a in self.actions if scope is None or a.get("scope") == scope]

    def drop(self, action: Dict) -> None:
        self.actions = [a for a in self.actions if a is not action]
        self.save()


def _put(src: str, dest: str, mode: int = 0o644) -> None:
    """dest becomes a copy of src, replaced in one step (a running game keeps the file it has open)."""
    tmp = dest + ".decky-xess-new"
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def put_file(src: str, dest: str, scope: str, m: Manifest, backup_suffix: str = ".decky-xess-orig") -> str:
    """dest becomes a copy of src, recorded: "create" for a new file, "replace" (the old one kept as
    dest + backup_suffix) for an existing one that differs. Returns what was done."""
    if os.path.isfile(dest):
        if sha256_file(dest) == sha256_file(src):
            return "same"
        backup = dest + backup_suffix
        if os.path.exists(backup):
            raise SetupError("%s exists already; nothing changed" % backup)
        shutil.copy2(dest, backup)
        _put(src, dest)
        m.add({"kind": "replace", "scope": scope, "path": dest, "backup": backup, "sha256": sha256_file(dest)})
        return "replaced"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    _put(src, dest)
    m.add({"kind": "create", "scope": scope, "path": dest, "sha256": sha256_file(dest)})
    return "created"


def make_dir(path: str, scope: str, m: Manifest) -> None:
    if os.path.isdir(path):
        return
    os.makedirs(path)
    m.add({"kind": "mkdir", "scope": scope, "path": path, "mark": None})


def put_text(text: str, dest: str, scope: str, m: Manifest) -> None:
    """A configuration file the plugin writes, which the tool it configures may change later (OptiScaler saves
    its menu there): removed at undo whatever it holds then. An existing file is not replaced."""
    if os.path.exists(dest):
        raise SetupError("%s exists already; nothing changed" % dest)
    atomic_write(dest, text)
    m.add({"kind": "create", "scope": scope, "path": dest, "sha256": sha256_file(dest), "owned": True})


def note_generated(path: str, scope: str, m: Manifest) -> None:
    """A file a tool of the plugin's makes later (a log): removed at undo when it exists."""
    m.add({"kind": "create", "scope": scope, "path": path, "sha256": None, "owned": True})


def _replace_with_shim(f: str, shim: str, scope: str, m: Manifest) -> None:
    backup = f + ".stock"
    if not os.path.isfile(backup) or sha256_file(backup) != sha256_file(f):
        shutil.copy2(f, backup)   # a stock file newer than the old backup (a Proton update) replaces it
    _put(shim, f)
    m.add({"kind": "replace", "scope": scope, "path": f, "backup": backup, "sha256": sha256_file(f)})


HOOK_TEMPLATE = '''# xess-xmx proton hook, written by decky-xess for {pkg}.
# Proton reads this file at each game start. It runs xess-xmx-linux's tools/proton-hook.py (the launch options
# of the package's docs/launch-options.md; nothing for a game without them), then user_settings.user.py, where
# your own Proton settings go. decky-xess and the package's uninstall.sh remove it.
import os as _os
user_settings = {{}}
_hook = {hook}
# The same scan as in the panel, without relying on a Decky installation or changing Proton's import path.
MARKS = {marks}
MAX_DEPTH = {depth}
MAX_ENTRIES = {entries}
{scanner}
_game = _os.environ.get("STEAM_COMPAT_INSTALL_PATH", "")
_clear = _os.environ.pop("DECKY_XESS_ANTICHEAT_CLEAR", None)
if (not _game or _clear != _game) and (_os.environ.get("XESS") or _os.environ.get("FSR") == "xess"):
    _found = anticheat(_game)
    if _found:
        _os.environ.pop("XESS", None)
        if _os.environ.get("FSR") == "xess":
            _os.environ.pop("FSR")
        import sys as _sys
        _sys.stderr.write("decky-xess: anti-cheat (%s): no library swap\\n" % ", ".join(sorted(_found)))
try:
    if _os.path.isfile(_hook):
        with open(_hook) as _f:
            exec(compile(_f.read(), _hook, "exec"),
                 {{"__file__": _hook, "__name__": "xess_xmx_hook", "SETTINGS": user_settings}})
except Exception as _e:
    import sys as _sys
    _sys.stderr.write("decky-xess: proton hook: %s\\n" % _e)
_own = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "user_settings.user.py")
if _os.path.isfile(_own):
    _g = {{"__file__": _own}}
    with open(_own) as _f:
        exec(compile(_f.read(), _own, "exec"), _g)
    user_settings.update(_g.get("user_settings", {{}}))
'''


def hook_text(pkg_dir: str) -> str:
    import inspect
    from . import gamefiles
    return HOOK_TEMPLATE.format(pkg=pkg_dir, hook=json.dumps(os.path.join(pkg_dir, "tools", "proton-hook.py")),
                                scanner=inspect.getsource(gamefiles.anticheat), marks=gamefiles.MARKS,
                                depth=gamefiles.MAX_DEPTH, entries=gamefiles.MAX_ENTRIES)


def refresh_hook(action: Dict, pkg_dir: str, m: Manifest) -> bool:
    """Update only our unchanged hook, without installing a shim or moving any user's settings."""
    u = action["path"]
    if action["kind"] != "hook" or os.path.basename(u) != "user_settings.py" or os.path.islink(u) or \
            not _same(u, action.get("sha256")):
        return False
    owner = shims.hook_package(u)
    if not owner or os.path.realpath(owner) != os.path.realpath(pkg_dir):
        return False
    if not write_if_changed(u, hook_text(pkg_dir)):
        return False
    m.add(dict(action, sha256=sha256_file(u)))
    return True


def move_to_package(m: Manifest, olds: List[str], new: str) -> List[str]:
    """After an update: the shims and ControlLib.dll the plugin put into Protons and prefixes become the new
    release's, and its Proton hooks run the new release's proton-hook.py. Only files still as the plugin wrote them
    (from one of olds, the older releases): a file changed since stays, as does a game folder's copy."""
    files = {"igdext64.dll": (os.path.join(new, "igdext64.dll"), shims.is_shim),
             "controllib.dll": (os.path.join(new, "ControlLib.dll"),
                                lambda p: file_contains(p, package.CONTROLLIB_MARK))}
    known = {}
    for old in olds:
        for name, (src, _) in files.items():
            p = os.path.join(old, os.path.basename(src))
            if os.path.isfile(p):
                known.setdefault(name, set()).add(sha256_file(p))
    real_olds = {os.path.realpath(o) for o in olds}
    notes = []
    moved = 0
    for a in m.actions:
        path = a["path"]
        if a["scope"].startswith("inject:") or os.path.islink(path) or not _same(path, a.get("sha256")):
            continue
        name = os.path.basename(path).lower()
        if a["kind"] in ("replace", "create") and name in files:
            src, looks = files[name]
            if not os.path.isfile(src) or a["sha256"] == sha256_file(src):
                continue
            # a copy of an older release's file (when that release is gone: one that looks like the package's)
            from_old = a["sha256"] in known[name] if known.get(name) else looks(path)
            if not from_old:
                continue
            _put(src, path)
            a.update(sha256=sha256_file(path), time=time.time())
            moved += 1
        elif a["kind"] == "hook":
            owner = shims.hook_package(path)
            if owner and os.path.realpath(owner) in real_olds:
                atomic_write(path, hook_text(new))
                a.update(sha256=sha256_file(path), time=time.time())
                moved += 1
    if moved:
        m.save()
        notes.append("%d shims and hooks in Steam's folders moved to %s" % (moved, os.path.basename(new)))
    return notes


def shim_proton(proton_dir: str, pkg_dir: str, m: Manifest, scope: Optional[str] = None) -> List[str]:
    """The shim in place of the Proton's own igdext64.dll, and the launch hook. Returns notes."""
    scope = scope or proton_dir
    notes = []
    shim = os.path.join(pkg_dir, "igdext64.dll")
    f = os.path.join(proton_dir, shims.PROTON_IGDEXT)
    if os.path.isfile(f):
        if not shims.is_shim(f):
            _replace_with_shim(f, shim, scope, m)
        elif sha256_file(f) != sha256_file(shim):
            notes.append("%s: a shim of another xess-xmx-linux install is there; left as it is" % f)
    u = os.path.join(proton_dir, "user_settings.py")
    owner = shims.hook_package(u) if os.path.isfile(u) else None
    if os.path.isfile(u) and owner is not None:
        if os.path.realpath(owner) != os.path.realpath(pkg_dir):
            notes.append("%s runs the hook of %s; left as it is" % (u, owner))
            return notes
        for action in m.actions:
            if action["path"] == u and action["kind"] == "hook":
                refresh_hook(action, pkg_dir, m)
                break
        return notes
    moved = False
    if os.path.isfile(u):
        own = os.path.join(proton_dir, "user_settings.user.py")
        if os.path.exists(own):
            raise SetupError("%s and user_settings.user.py both exist; nothing changed in this Proton" % u)
        os.replace(u, own)
        moved = True
    try:
        atomic_write(u, hook_text(pkg_dir))
    except Exception:
        if moved:
            os.replace(own, u)
        raise
    m.add({"kind": "hook", "scope": scope, "path": u, "moved_user": moved, "sha256": sha256_file(u)})
    return notes


def shim_prefix(compatdata: str, pkg_dir: str, m: Manifest, scope: Optional[str] = None) -> List[str]:
    """The shim in each driver store folder igd_faux.inf_1 of the prefix, ControlLib.dll in system32."""
    scope = scope or compatdata
    notes = []
    repos = shims.filerepositories(compatdata)
    if not repos:
        raise SetupError("the prefix %s is not set up yet: start the game once with Proton" % compatdata)
    shim = os.path.join(pkg_dir, "igdext64.dll")
    for r in repos:
        faux = [os.path.join(r, e) for e in sorted(os.listdir(r)) if e.lower() == "igd_faux.inf_1"]
        if not faux:
            d = os.path.join(r, "igd_faux.inf_1")
            os.mkdir(d)
            with open(os.path.join(d, FAUX_MARK), "w"):
                pass
            m.add({"kind": "mkdir", "scope": scope, "path": d, "mark": os.path.join(d, FAUX_MARK)})
            faux = [d]
        for d in faux:
            f = os.path.join(d, "igdext64.dll")
            if not os.path.exists(f):
                _put(shim, f)
                m.add({"kind": "create", "scope": scope, "path": f, "sha256": sha256_file(f)})
            elif not shims.is_shim(f):
                _replace_with_shim(f, shim, scope, m)
    cl = os.path.join(shims.system32(compatdata), "ControlLib.dll")
    if not os.path.exists(cl):
        _put(os.path.join(pkg_dir, "ControlLib.dll"), cl)
        m.add({"kind": "create", "scope": scope, "path": cl, "sha256": sha256_file(cl)})
    elif shims.prefix_state(compatdata)["controllib"] == "other":
        notes.append("%s is not the package's; left as it is" % cl)
    return notes


def _same(path: str, digest: Optional[str]) -> bool:
    return os.path.isfile(path) and digest is not None and sha256_file(path) == digest


def undo(m: Manifest, scope: Optional[str] = None, match: Optional[Callable[[Dict], bool]] = None,
         rollback: bool = False) -> List[str]:
    """Undoes the recorded changes (of one Proton or prefix, or all), newest first. A file changed since (Proton
    put its own back, the user edited it) stays, as does its backup."""
    log = []
    actions = []
    for a in m.scoped(scope):
        if match and not match(a):
            continue
        lib = steam.library_of(a["path"])
        if lib and not steam.available(lib):
            log.append("library offline; kept record for " + a["path"])
            continue
        actions.append(a)
    for a in reversed(actions):
        kind, path = a["kind"], a["path"]
        if kind == "replace":
            backup = a.get("backup") or path + ".stock"
            if _same(path, a.get("sha256")) and os.path.isfile(backup):
                os.replace(backup, path)
                log.append("restored " + path)
            elif os.path.isfile(path) and not _same(path, a.get("sha256")) and os.path.isfile(backup):
                log.append("kept %s (changed since) and its backup %s" % (path, backup))
            elif not os.path.exists(path) and os.path.isfile(backup):
                os.replace(backup, path)
                log.append("restored " + path)
        elif kind == "create":
            if _same(path, a.get("sha256")) or (a.get("owned") and os.path.isfile(path)):
                os.unlink(path)
                log.append("removed " + path)
        elif kind == "mkdir":
            mark = a.get("mark")
            if mark and os.path.isfile(mark):
                os.unlink(mark)
            try:
                os.rmdir(path)
                log.append("removed " + path)
            except OSError:
                pass
        elif kind == "hook":
            if _same(path, a.get("sha256")):
                os.unlink(path)
                log.append("removed " + path)
                own = os.path.join(os.path.dirname(path), "user_settings.user.py")
                if a.get("moved_user") and os.path.isfile(own):
                    os.replace(own, path)
                    log.append("restored your " + path)
        if not rollback:
            m.drop(a)
    if rollback and actions:
        # Free the space first: a failed save may be the reason for rolling back.
        m.actions = [a for a in m.actions if a not in actions]
        m.save()
    return log


def remove_package(paths: Paths, m: Manifest) -> List[str]:
    """Everything the plugin set up: the changes in Steam's folders, the package, the wrapper, the download."""
    log = undo(m)
    if m.actions:
        raise SetupError("library offline: reconnect it before removing the package")
    for d in (paths.pkg_root, paths.downloads, os.path.join(paths.base, "lib")):
        if os.path.isdir(d):
            shutil.rmtree(d)
            log.append("removed " + d)
    for p in (paths.wrapper, os.path.join(paths.bin, "decky-xess-global")):
        if os.path.isfile(p):
            os.unlink(p)
            log.append("removed " + p)
    return log
