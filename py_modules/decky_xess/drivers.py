"""The Intel Vulkan driver games get: the three choices the panel offers, what each supports, and a game's own
choice in its Steam launch options (VK_DRIVER_FILES before %command%).

- system: the distribution's Mesa (Bazzite's), the Intel ICD in /usr/share/vulkan/icd.d.
- stable: xess-xmx-linux's Mesa build without the XMX patches (PACKAGE["stable"]), through an ICD manifest the plugin
  keeps at run/intel_icd.stable.x86_64.json: a game's choice keeps its path when the package is updated.
- main: a Mesa main build in the home folder: MAIN_DIR (David's), else the only ~/mesa-main-* with an Intel ICD.

"XMX supported" means: an Intel GPU of the layer's list, a 64-bit x86 Intel driver of a Mesa version the layer has
tables for, and not one of the package's patched builds (driver.layer_support). It does not mean tested in a game.

Pure reads, except write_stable_icd. Functions take the panel's context (home, paths, system_icd, sys_drm,
lib_dirs) without importing it."""

import glob
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from . import driver, gpu, launchopts, package
from .sysutil import write_if_changed

DRIVER_IDS = ("system", "stable", "main")
GAME_CHOICES = DRIVER_IDS + ("default",)
MAIN_DIR = "mesa-main-c3d4571"
ICD_REL = os.path.join("share", "vulkan", "icd.d", "intel_icd.x86_64.json")
STABLE_ICD = "intel_icd.stable.x86_64.json"
OS_RELEASE = "/etc/os-release"
_BARE = re.compile(r"^[A-Za-z0-9_@%+=:,./~${}-]+$")


class EditError(launchopts.EditError):
    pass


class ManualError(EditError):
    """The game's driver was set in Steam: replacing it needs the player's consent for exactly that input."""


# --- the three choices ------------------------------------------------------------------------------------------

def system_name(os_release: str = OS_RELEASE) -> str:
    try:
        with open(os_release, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("NAME="):
                    name = line[5:].strip().strip("\"'")
                    if name:
                        return name
    except OSError:
        pass
    return "System"


def stable_icd(paths) -> str:
    return os.path.join(paths.base, "run", STABLE_ICD)


def stable_library(pkg: Optional[str], spec: Dict = package.PACKAGE) -> Optional[str]:
    return os.path.join(pkg, "lib", "mesa-" + spec["stable"], "libvulkan_intel.so") if pkg else None


def write_stable_icd(paths, pkg: Optional[str]) -> Optional[str]:
    """The ICD manifest of the package's stable build; None when this package has none."""
    lib = stable_library(pkg)
    if not lib or not os.path.isfile(lib):
        return None
    path = stable_icd(paths)
    write_if_changed(path, json.dumps({"file_format_version": "1.0.1",
                                       "ICD": {"library_path": lib, "library_arch": "64", "api_version": "1.4.0"}},
                                      indent=4) + "\n")
    return path


def find_main(home: str) -> Dict:
    """{"icd": path, "found": bool, "reason": ...}; icd is where MAIN_DIR's would be when none is found."""
    preferred = os.path.join(home, MAIN_DIR, ICD_REL)
    if os.path.isfile(preferred):
        return {"icd": preferred, "found": True, "reason": None}
    builds = sorted(glob.glob(os.path.join(home, "mesa-main*", ICD_REL)))
    if len(builds) == 1:
        return {"icd": builds[0], "found": True, "reason": None}
    if builds:
        return {"icd": preferred, "found": False, "reason": "Several Mesa main builds in the home folder"}
    return {"icd": preferred, "found": False, "reason": "Not installed"}


def _short(path: str, home: str) -> str:
    return "~" + path[len(home):] if home and (path + "/").startswith(home.rstrip("/") + "/") else path


def _real(p: Optional[str]) -> Optional[str]:
    return os.path.realpath(p) if p else None


def candidates(ctx, pkg: Optional[str]) -> Dict[str, Dict]:
    """id -> {"id", "icd", "icd_paths", "library", "info", "available", "reason", "source"}. pkg: the plugin's
    package in use (games._pkg_dir); stable only comes from the pinned release."""
    out: Dict[str, Dict] = {}
    info = driver.read_icd(ctx.system_icd, ctx.lib_dirs)
    ok = info["exists"] and info["library_exists"]
    out["system"] = {"id": "system", "icd": ctx.system_icd, "icd_paths": [ctx.system_icd], "library": info["library"],
                     "info": info, "available": ok, "reason": None if ok else "Not installed",
                     "source": system_name(getattr(ctx, "os_release", OS_RELEASE))}

    pinned = ctx.paths.pkg_dir()
    lib = stable_library(pinned)
    path = stable_icd(ctx.paths)
    legacy = os.path.join(ctx.paths.base, "run", "intel_icd.%s.json" % package.PACKAGE["stable"])
    ok = bool(lib and os.path.isfile(lib))
    if ok:
        reason = None
    elif pkg and os.path.isfile(os.path.join(pkg, "xmx-stock.sh")) and _real(pkg) != _real(pinned):
        reason = "Not in xess-xmx-linux %s: update to %s" % (package.state(pkg)["version"] or "?",
                                                             package.PACKAGE["version"])
    else:
        reason = "Not installed"
    out["stable"] = {"id": "stable", "icd": path, "icd_paths": [path, legacy], "library": lib,
                     "info": {"json": path, "exists": ok, "library": lib, "library_exists": ok, "arch": "64",
                              "kind": "intel"},
                     "available": ok, "reason": reason, "source": "xess-xmx-linux"}

    m = find_main(ctx.home)
    info = driver.read_icd(m["icd"], ctx.lib_dirs)
    ok = m["found"] and info["exists"] and info["library_exists"]
    out["main"] = {"id": "main", "icd": m["icd"], "icd_paths": [m["icd"]], "library": info["library"], "info": info,
                   "available": ok, "reason": None if ok else (m["reason"] or "Driver library missing"),
                   "source": _short(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(m["icd"])))),
                                    ctx.home)}
    for c in out.values():
        mesa = driver.mesa_version(c["library"]) if c["available"] else None
        c["mesa"] = mesa["version"] if mesa else None
    return out


def _xmx(c: Dict, the_gpu: Optional[Dict], gpu_ids: Optional[Dict[int, str]], pkg: Optional[str]
         ) -> Tuple[Optional[bool], Optional[str]]:
    if not c["available"]:
        return None, c["reason"]
    info, lib = c["info"], c["library"]
    if str(info.get("arch")) != "64" or driver.elf_machine(lib) == "other":
        return False, "Not a 64-bit x86 driver"
    drv = {"icd": info, "icd_info": [info], "mesa": driver.mesa_version(lib), "source": c["id"],
           "package_driver": bool(pkg and driver._patched_package_driver(lib, pkg))}
    sup = driver.layer_support(drv, the_gpu, gpu_ids)
    if sup["ok"] is True:
        return True, None
    if the_gpu is None:
        return False, "No Intel GPU found"
    if gpu_ids is None:
        return None, "Unknown until xess-xmx-linux is set up"
    if the_gpu["device"] not in gpu_ids:
        return False, "This GPU isn't in the layer's list"
    if drv["package_driver"]:
        return False, "A patched xess-xmx-linux build"
    if not drv["mesa"]:
        return None, "Couldn't read the Mesa version"
    if drv["mesa"]["series"] not in driver.LAYER_MESA:
        return False, "The layer doesn't support Mesa %s" % drv["mesa"]["series"]
    return False, sup["reason"]


def options(ctx, cands: Dict[str, Dict], pkg: Optional[str]) -> List[Dict]:
    """The Option list of the panel's contract, in the order system, stable, main."""
    ids = package.read_gpu_ids(os.path.join(pkg, "layer", "gpu-ids.txt")) if pkg else None
    the_gpu = gpu.intel_gpu(ctx.sys_drm)
    out = []
    for i in DRIVER_IDS:
        c = cands[i]
        xmx, reason = _xmx(c, the_gpu, ids, pkg)
        out.append({"id": i, "mesa": c["mesa"], "source": c["source"], "available": c["available"], "xmx": xmx,
                    "reason": reason})
    return out


def config_driver(choice: str, cands: Dict[str, Dict]) -> Dict:
    """The global configuration's driver entry for a choice."""
    if choice == "system":
        return {"kind": "system", "icd": None}
    if choice == "stable":
        return {"kind": "stable", "icd": None}
    if choice == "main":
        return {"kind": "icd", "icd": cands["main"]["icd"]}
    raise ValueError("unknown driver: %r" % (choice,))


# --- which driver an ICD manifest or an environment means --------------------------------------------------------

def identify(icd: str, cands: Dict[str, Dict], lib_dirs=driver.LIB_DIRS) -> Dict:
    """ObservedDriver {"id": system/stable/main/custom, "mesa"} of one Intel ICD manifest: by its path, else by
    the library it names."""
    info = driver.read_icd(icd, lib_dirs)
    real, lib = _real(icd), _real(info["library"])
    mesa = driver.mesa_version(info["library"]) if info["library_exists"] else None
    for i in DRIVER_IDS:
        c = cands[i]
        if real in [_real(p) for p in c["icd_paths"]] or (lib and c["library"] and lib == _real(c["library"])):
            return {"id": i, "mesa": mesa["version"] if mesa else c["mesa"]}
    return {"id": "custom", "mesa": mesa["version"] if mesa else None}


def _intel(infos: List[Dict]) -> List[int]:
    """Indexes of the 64-bit Intel ANV entries (a missing intel_icd* manifest counts: it is still meant as one)."""
    return [n for n, i in enumerate(infos) if i["kind"] == "intel" and str(i["arch"]) != "32"]


def observe_env(env: Optional[Dict[str, str]], ctx, cands: Dict[str, Dict]) -> Optional[Dict]:
    """The Intel driver of an environment (Steam's): its VK_DRIVER_FILES, else the system's ICD."""
    if env is None:
        return None
    var = env.get("VK_DRIVER_FILES") or env.get("VK_ICD_FILENAMES")
    if not var:
        return identify(ctx.system_icd, cands, ctx.lib_dirs)
    icds = [p for p in var.split(":") if p]
    infos = [driver.read_icd(p, ctx.lib_dirs) for p in icds]
    intel = _intel(infos)
    return identify(icds[intel[0]], cands, ctx.lib_dirs) if intel else {"id": "custom", "mesa": None}


# --- a game's choice in its launch options -------------------------------------------------------------------------

def _unclear(reason: str, parsed=None) -> Dict:
    return {"selected": None, "owner": "unknown", "pin": None, "blocked": reason, "parsed": parsed, "word": None}


def analyze(options: Optional[str], ctx, cands: Dict[str, Dict], record: Optional[Dict] = None,
            added: Optional[List[str]] = None) -> Dict:
    """What the launch options choose: {"selected": default/system/stable/main/custom/None, "owner":
    inherited/plugin/steam/unknown, "pin": ObservedDriver or None, "blocked": why an edit is unsafe or None}, and
    for plan(): the parsed string, the driver word, its entries, the plugin's own XMX_STOCK_ICD word.
    record: the plugin's driver record of the game; added: the words the plugin's wrapper edit put in."""
    if options is None:
        return _unclear("Steam didn't return the launch options.")
    p = launchopts.parse(options)
    if p.problems:
        return _unclear("The launch options can't be read: %s." % "; ".join(p.problems), p)
    names = launchopts.DRIVER_VARS + (launchopts.STOCK_ICD,)
    base = {"parsed": p, "word": None, "var": None, "raw": [], "intel": None, "stock": None, "blocked": None}
    if p.command is None:
        if any(re.match(r"(%s)=" % "|".join(names), w.text) for w in p.words):
            return _unclear("A driver variable without %command%.", p)
        return dict(base, selected="default", owner="inherited", pin=None)
    operators = any(w.text in launchopts._OPERATORS for w in p.words[:p.command])
    found = [(n, i) for n, i in p.order if n in launchopts.DRIVER_VARS]
    stocks = [i for n, i in p.order if n == launchopts.STOCK_ICD]
    if len(found) > 1 or len(stocks) > 1:
        return _unclear("More than one driver variable.", p)
    if operators and (found or stocks):
        return _unclear("Several commands before %command%.", p)
    stock = stocks[0] if stocks else None
    own_stock = stock is not None and added is not None and p.words[stock].text in added
    res = dict(base, stock=stock if own_stock else None)
    if operators:
        return dict(res, selected="default", owner="inherited", pin=None, blocked="Several commands before %command%.")
    pins = []
    if found:
        name, idx = found[0]
        w = p.words[idx]
        value = w.value[len(name) + 1:]
        raw = value.split(":")
        expanded = launchopts._expand(value, ctx.home, w.single).split(":")
        for e in expanded:
            if not e or "$" in e or not os.path.isabs(e):
                return _unclear("Can't resolve the driver path %r." % (e,), p)
        infos = [driver.read_icd(e, ctx.lib_dirs) for e in expanded]
        intel = _intel(infos)
        if len(intel) > 1:
            return _unclear("More than one Intel driver in %s." % name, p)
        res.update(word=idx, var=name, raw=raw, intel=intel[0] if intel else None)
        pins.append(identify(expanded[intel[0]], cands, ctx.lib_dirs) if intel else {"id": "custom", "mesa": None})
    if stock is not None and not own_stock:
        w = p.words[stock]
        value = launchopts._expand(w.value[len(launchopts.STOCK_ICD) + 1:], ctx.home, w.single)
        entries = [e for e in value.split(":") if e]
        infos = [driver.read_icd(e, ctx.lib_dirs) for e in entries]
        intel = _intel(infos)
        pin = identify(entries[intel[0]], cands, ctx.lib_dirs) if len(intel) == 1 else {"id": "custom", "mesa": None}
        if pins and pins[0] != pin:
            return _unclear("VK_DRIVER_FILES and XMX_STOCK_ICD pick different drivers.", p)
        pins = [pin]
        res["blocked"] = "XMX_STOCK_ICD in the launch options also picks a driver."
    if not pins:
        return dict(res, selected="default", owner="inherited", pin=None)
    plugin = bool(record and res["word"] is not None and record.get("token") == p.words[res["word"]].text)
    return dict(res, selected=pins[0]["id"], owner="plugin" if plugin else "steam", pin=pins[0])


def _value_text(word: launchopts.Word, name: str, raw: List[str]) -> str:
    """The driver word with new entries, quoted the way it was: bare stays bare where it can, $HOME and ~ keep
    their meaning."""
    value = ":".join(raw)
    written = word.text[len(name) + 1:]
    if not any(c in written for c in "'\"\\") and _BARE.match(value):
        return name + "=" + value
    if word.single:
        return name + "=" + launchopts.quote(value)
    if not any(c in value for c in "\"\\`"):
        return '%s="%s"' % (name, value)
    return name + "=" + launchopts.quote(value)


def plan(options: str, a: Dict, choice: str, target: Optional[str], replace_manual: bool) -> Dict:
    """The edit for one choice: {"options", "changed", "token" (the driver word written, None when removed),
    "displaced" (the hand-written word it replaces), "stock": (old text, new text or None) of the plugin's
    XMX_STOCK_ICD, "had_command"}. Raises EditError when the edit would be unsafe, ManualError when it would
    replace or remove a choice made in Steam without replace_manual."""
    if choice not in GAME_CHOICES:
        raise ValueError("unknown driver: %r" % (choice,))
    same = {"options": options, "changed": False, "token": None, "displaced": None, "stock": None,
            "had_command": a["parsed"] is None or a["parsed"].command is not None}
    if a["selected"] == choice:
        return same
    if a["blocked"]:
        raise EditError(a["blocked"])
    p = a["parsed"]
    if a["owner"] == "steam" and not replace_manual:
        raise ManualError("This driver was set in Steam. Confirm to replace it.")
    edits: List[Tuple[int, int, str]] = []
    word = p.words[a["word"]] if a["word"] is not None else None
    stock = p.words[a["stock"]] if a["stock"] is not None else None
    displaced = word.text if word is not None and a["owner"] == "steam" else None
    token = None
    new_stock = None
    if choice == "default":
        for w in (word, stock):
            if w is not None:
                s, e = launchopts._span(options, w, True)
                edits.append((s, e, ""))
    else:
        if word is not None:
            raw = list(a["raw"])
            if a["intel"] is None:
                raw.insert(0, target)
            else:
                raw[a["intel"]] = target
            token = _value_text(word, a["var"], raw)
            edits.append((word.start, word.end, token))
        else:
            token = "VK_DRIVER_FILES=" + launchopts.quote(target)
            if p.command is None:
                text = token + " " + launchopts.COMMAND + (" " + options if options.strip() else "")
                return dict(same, options=text, changed=True, token=token, had_command=False)
            edits.append((p.words[0].start, p.words[0].start, token + " "))
        if stock is not None:
            new_stock = launchopts.STOCK_ICD + "=" + launchopts.quote(target)
            edits.append((stock.start, stock.end, new_stock))
    new = options
    for s, e, text in sorted(edits, reverse=True):
        new = new[:s] + text + new[e:]
    return dict(same, options=new, changed=new != options, token=token, displaced=displaced,
                stock=(stock.text, new_stock) if stock is not None else None)


def restore(current: str, record: Dict) -> str:
    """Undo the plugin's driver choice: the string from before it when Steam still has the one it confirmed, else
    its word taken out (a hand-written word it replaced goes back in its place)."""
    if record.get("original") is not None and record.get("applied") is not None and current == record["applied"]:
        return record["original"]
    token = record.get("token")
    if not token:
        return current
    p = launchopts.parse(current)
    if p.problems:
        raise launchopts.EditError("launch options not understood: " + "; ".join(p.problems))
    limit = p.command if p.command is not None else 0
    hits = [w for w in p.words[:limit] if w.text == token]
    if len(hits) != 1:
        return current
    w = hits[0]
    if record.get("displaced"):
        return current[:w.start] + record["displaced"] + current[w.end:]
    s, e = launchopts._span(current, w, True)
    new = current[:s] + current[e:]
    return new if record.get("had_command", True) else strip_command(new)


def strip_command(s: str) -> str:
    """Take out a %command% the plugin put in front of options that had none, once nothing else stands before it."""
    q = launchopts.parse(s)
    if q.command == 0 and not s[:q.words[0].start].strip():
        rest = s[q.words[0].end:]
        return rest[1:] if rest.startswith(" ") else rest
    return s
