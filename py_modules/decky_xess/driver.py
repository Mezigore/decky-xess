"""Which Intel Vulkan driver a game loads, its Mesa version, and whether xess-xmx-linux's layer serves it."""

import json
import os
import re
import struct
from typing import Dict, List, Optional

from . import launchopts

SYSTEM_ICD = "/usr/share/vulkan/icd.d/intel_icd.x86_64.json"
LIB_DIRS = ("/usr/lib64", "/usr/lib/x86_64-linux-gnu", "/usr/lib")
# the Mesa versions the layer has serialized-shader layout tables for (layer/README.md and docs/install.md of
# releases 20261219 and 20261226)
LAYER_MESA = ("26.1", "26.3", "27.0")
# the 27.0 table follows Mesa main of 2026-12-06 (3c83f865bfe): a newer development build may have moved on
LAYER_DEVEL_NOTE = "a Mesa development build: the layer's 27.0 table follows Mesa main of 2026-12-06"

_MESA = re.compile(rb"Mesa (\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.]+)?(?: \(git-([0-9a-f]{6,40})\))?")
# distribution builds may only name the version elsewhere: the ELF package note (Fedora's
# {"type":"rpm","name":"mesa","version":"26.3.2-1.fc45",...}) or the debug link (libvulkan_intel.so-26.3.2-....debug)
_MESA_FALLBACK = re.compile(rb'"name":"mesa","version":"(\d+)\.(\d+)\.(\d+)()|'
                            rb'libvulkan_intel\.so-(\d+)\.(\d+)\.(\d+)()[-.]')
_cache: Dict[tuple, Optional[Dict]] = {}


def mesa_version(lib: str) -> Optional[Dict]:
    """{"version": "26.3.2", "series": "26.3", "devel": False, "git": None} from the strings of a Mesa driver."""
    try:
        st = os.stat(lib)
    except OSError:
        return None
    key = (lib, st.st_mtime, st.st_size)
    if key in _cache:
        return _cache[key]
    counts: Dict[tuple, int] = {}
    fallback: Dict[tuple, int] = {}
    git: Dict[tuple, str] = {}
    size = 4 << 20
    keep = 128   # longer than any match: one that starts in the last 128 bytes is counted with the next chunk
    try:
        with open(lib, "rb") as f:
            tail = b""
            chunk = f.read(size)
            while chunk:
                nxt = f.read(size)
                buf = tail + chunk
                for m in _MESA.finditer(buf):
                    if nxt and m.start() >= len(buf) - keep:
                        continue
                    k = (int(m.group(1)), int(m.group(2)), int(m.group(3)), (m.group(4) or b"").decode())
                    counts[k] = counts.get(k, 0) + 1
                    if m.group(5):
                        git[k] = m.group(5).decode()
                for m in _MESA_FALLBACK.finditer(buf):
                    if nxt and m.start() >= len(buf) - keep:
                        continue
                    g = [x for x in m.groups() if x is not None]
                    k = (int(g[0]), int(g[1]), int(g[2]), "")
                    fallback[k] = fallback.get(k, 0) + 1
                tail = buf[-keep:]
                chunk = nxt
    except OSError:
        return None
    if not counts:
        counts = fallback
    if not counts:
        _cache[key] = None
        return None
    k = max(counts, key=lambda c: (counts[c], c))
    res = {"version": "%d.%d.%d%s" % k, "series": "%d.%d" % k[:2], "devel": bool(k[3]), "git": git.get(k)}
    _cache[key] = res
    return res


def elf_machine(lib: str) -> Optional[str]:
    """"x86_64" for a 64-bit x86 ELF library, "other" for any other ELF, None when unreadable or not ELF."""
    try:
        with open(lib, "rb") as f:
            head = f.read(20)
    except OSError:
        return None
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    order = "<" if head[5] == 1 else ">"
    machine = struct.unpack(order + "H", head[18:20])[0]
    return "x86_64" if head[4] == 2 and machine == 62 else "other"


def read_icd(path: str, lib_dirs=LIB_DIRS) -> Dict:
    """An ICD manifest: the library it names and what kind of driver that is."""
    info = {"json": path, "exists": os.path.isfile(path), "library": None, "library_exists": False,
            "arch": None, "kind": "unknown"}
    if not info["exists"]:
        if os.path.basename(path).lower().startswith("intel_icd"):
            info["kind"] = "intel"
        return info
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        icd = data.get("ICD") or {}
        lib = str(icd.get("library_path") or "")
        info["arch"] = icd.get("library_arch")
    except (OSError, ValueError, AttributeError):
        return info
    if lib and "/" not in lib:
        lib = next((os.path.join(d, lib) for d in lib_dirs if os.path.exists(os.path.join(d, lib))),
                   os.path.join(lib_dirs[0], lib))
    elif lib and not os.path.isabs(lib):
        lib = os.path.normpath(os.path.join(os.path.dirname(path), lib))
    info["library"] = lib or None
    info["library_exists"] = bool(lib) and os.path.isfile(lib)
    base = os.path.basename(lib).lower()
    jbase = os.path.basename(path).lower()
    if "hasvk" in base or "hasvk" in jbase:
        info["kind"] = "intel-hasvk"
    elif "libvulkan_intel" in base or jbase.startswith("intel_icd"):
        info["kind"] = "intel"
    if info["arch"] is None:
        info["arch"] = "32" if re.search(r"i[36]86", jbase) else "64"
    return info


def driver_list(launch_options: str, session_env: Dict[str, str], home: str = "",
                system_icd: str = SYSTEM_ICD) -> Dict:
    """Where the game's driver list comes from: its launch options, else the session, else the system's ICD."""
    env = launchopts.environment(launch_options, home)
    for var in ("VK_DRIVER_FILES", "VK_ICD_FILENAMES", launchopts.STOCK_ICD):
        if env.get(var):
            return {"source": "launch options (%s)" % var, "variable": var, "icds": _split(env[var])}
    for var in ("VK_DRIVER_FILES", "VK_ICD_FILENAMES"):
        if session_env.get(var):
            return {"source": "session (%s)" % var, "variable": var, "icds": _split(session_env[var])}
    return {"source": "system", "variable": None, "icds": [system_icd]}


def _split(v: str) -> List[str]:
    return [p for p in v.split(":") if p]


def detect(launch_options: str, session_env: Dict[str, str], home: str = "", system_icd: str = SYSTEM_ICD,
           lib_dirs=LIB_DIRS, package_dir: Optional[str] = None) -> Dict:
    """The Intel driver a game will load: the 64-bit Intel ICD of its list, with the Mesa version of its library."""
    dl = driver_list(launch_options, session_env, home, system_icd)
    icds = [read_icd(p, lib_dirs) for p in dl["icds"]]
    intel = [i for i in icds if i["kind"] == "intel"]
    pick = next((i for i in intel if str(i["arch"]) == "64"), intel[0] if intel else None)
    res = dict(dl)
    res["icd_info"] = icds
    res["icd"] = pick
    res["intel_icds"] = [i["json"] for i in intel]
    res["mesa"] = mesa_version(pick["library"]) if pick and pick["library_exists"] else None
    res["package_driver"] = bool(pick and pick["library"] and package_dir and
                                 _patched_package_driver(pick["library"], package_dir))
    return res


def _patched_package_driver(lib: str, package_dir: str) -> bool:
    """A driver of xess-xmx-linux that runs the XMX kernels itself (its patched builds, or the forwarding library):
    not the layer route. Its unpatched builds (lib/mesa-stock-*, lib/mesa-perf-*) are ordinary drivers for it."""
    rel = os.path.relpath(os.path.realpath(lib), os.path.realpath(package_dir))
    if rel.startswith(".."):
        return False
    parts = rel.split(os.sep)
    return not (len(parts) >= 3 and parts[0] == "lib" and parts[1].startswith(("mesa-stock-", "mesa-perf-")))


def layer_support(drv: Dict, gpu: Optional[Dict], gpu_ids: Optional[Dict[int, str]]) -> Dict:
    """{"ok": True/False/None, "route": "layer", "reason": ...} for xess-xmx-linux's VK_LAYER_XESS_xmx."""
    def no(reason: str, ok: Optional[bool] = False) -> Dict:
        return {"ok": ok, "route": "layer", "reason": reason}

    if gpu is None:
        return no("no Intel GPU found")
    if gpu_ids is None:
        return no("xess-xmx-linux not installed: its GPU list is not known yet", None)
    gen = gpu_ids.get(gpu["device"])
    if gen is None:
        return no("GPU 0x%04x is not in the layer's list (Xe2 and Xe3 only)" % gpu["device"])
    icd = drv.get("icd")
    if not icd:
        kinds = [i["kind"] for i in drv.get("icd_info", [])]
        if "intel-hasvk" in kinds:
            return no("the driver list has only Intel's older hasvk driver")
        missing = [i["json"] for i in drv.get("icd_info", []) if not i["exists"]]
        if missing:
            return no("driver manifest missing: %s" % missing[0])
        return no("no Intel driver in the driver list (%s)" % drv.get("source"))
    if not icd["exists"]:
        return no("driver manifest missing: %s" % icd["json"])
    if not icd["library_exists"]:
        return no("driver library missing: %s" % icd["library"])
    if drv.get("package_driver"):
        return no("this is a patched driver of xess-xmx-linux; the plugin uses the layer route only")
    mesa = drv.get("mesa")
    if not mesa:
        return no("Mesa version of %s not found" % icd["library"])
    if mesa["series"] not in LAYER_MESA:
        return no("XMX not available with Mesa %s (the layer supports Mesa %s)"
                  % (mesa["version"], ", ".join(LAYER_MESA)))
    res = {"ok": True, "route": "layer", "reason": "layer: supported (%s, Mesa %s)" % (gen, mesa["version"]),
           "generation": gen}
    if mesa["devel"]:
        res["note"] = LAYER_DEVEL_NOTE
    return res
