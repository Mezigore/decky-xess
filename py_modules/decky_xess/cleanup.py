"""Verify uninstalls, clean up per-game records and return the whole setup to stock."""

import glob
import os
import re
import shutil
from typing import Dict, List, Optional

from . import drivers, globalmode, installer, launchopts, optiscaler, overlay, report, session, state, steam, verify
from .games import WriteRefused, _check_libraries, _names, _needs_options, _restore, require_writes
from .sysutil import locked, state_lock


def _record_ids(ctx: report.Context, m: installer.Manifest) -> List[int]:
    ids = set(state.game_ids(ctx.paths))
    for pattern in (os.path.join(ctx.paths.runs, "*.run"), os.path.join(ctx.paths.runs, "*.result.json"),
                    os.path.join(ctx.paths.runs, "*.start.json")):
        for p in glob.glob(pattern):
            name = os.path.basename(p).split(".")[0]
            if name.isdigit():
                ids.add(int(name))
    for a in m.actions:
        sc = str(a.get("scope", ""))
        if sc.startswith("inject:") and sc[7:].isdigit():
            ids.add(int(sc[7:]))
    return sorted(ids)


_PREFIX = re.compile(r"/steamapps/compatdata/(\d+)/")


def _installed(libs: Dict, appid: int) -> bool:
    return any(os.path.lexists(os.path.join(lib, "steamapps", "appmanifest_%d.acf" % appid)) for lib in libs)


def _prune_prefixes(m, libs, ids):
    """Global mode touches prefixes even for games the panel has never managed."""
    gone = set()
    for a in m.scoped(globalmode.SCOPE):
        path = a["path"]
        match = _PREFIX.search(path)
        if not match or int(match.group(1)) in ids:
            continue
        lib = steam.library_of(path)
        if lib not in libs or not steam.available(lib):
            continue
        try:
            os.lstat(path[:match.end() - 1])
        except FileNotFoundError:
            gone.add(id(a))
        except OSError:
            pass
    if gone:
        m.actions = [a for a in m.actions if id(a) not in gone]
        m.save()


def _leftover(ctx, appid, m, libs):
    if _installed(libs, appid):
        raise WriteRefused("the game is installed: switch the plugin off in it instead")
    st = state.load_game(ctx.paths, appid)
    last = verify.saved_result(ctx.paths, appid)
    files = [a["path"] for a in m.scoped(optiscaler.scope(appid))]
    install = st.get("install_path") or st["settings"]["install_path"] or last.get("install_path")
    paths = [p for p in [install, st["settings"]["inject_dir"], *files] if p]
    missing = steam.missing_state(libs, appid, paths)
    if missing != "uninstalled":
        raise WriteRefused(missing + ": cannot verify the uninstall")
    folders = set()
    for p in paths:
        common = os.path.join(steam.library_of(p), "steamapps", "common")
        rel = os.path.relpath(p, common)
        folder = os.path.join(common, rel.split(os.sep)[0])
        if rel in (".", "..") or rel.startswith("../") or os.path.islink(folder) or \
                os.path.realpath(p) != os.path.abspath(p) or (p == install and os.path.normpath(p) != folder):
            raise WriteRefused("not a direct game folder or a link: " + p)
        folders.add(folder)
    if len(folders) > 1:
        raise WriteRefused("more than one recorded game folder")
    folder = next(iter(folders), None)
    if folder and os.path.isdir(folder):
        for lib in libs:
            if not steam.available(lib):
                continue
            for mf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
                info = steam.read_manifest(mf)
                if not info or not info["installdir"]:
                    raise WriteRefused("cannot check folder ownership: " + mf)
                owner = os.path.realpath(os.path.join(lib, "steamapps", "common", info["installdir"]))
                if os.path.commonpath([folder, owner]) in (folder, owner):
                    raise WriteRefused("another installed app uses this folder: " + info["appid"])
    else:
        folder = None
    return {"appid": appid, "folder": folder, "plugin_files": [p for p in files if os.path.exists(p)],
            "name": st.get("name") or last.get("name") or (os.path.basename(folder) if folder else str(appid))}


def _checked_leftover(ctx, appid, m):
    if appid not in _record_ids(ctx, m):
        raise WriteRefused("no per-game record")
    return _leftover(ctx, appid, m, steam.libraries(ctx.steam_root))


def leftover_size(ctx: report.Context, appid: int) -> Dict:
    folder = _checked_leftover(ctx, appid, installer.Manifest(ctx.paths.manifest))["folder"]
    return {"folder": folder, "folder_size": _size(folder) if folder else 0}


def _size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


@locked
def uninstalled_games(ctx: report.Context) -> List[Dict]:
    """Only offer cleanup when we know the game's library is still here."""
    out = []
    if not ctx.steam_root:
        return out
    m = installer.Manifest(ctx.paths.manifest)
    libs = steam.libraries(ctx.steam_root)
    ids = _record_ids(ctx, m)
    if not state.load_plugin_settings(ctx.paths)["read_only"]:
        _prune_prefixes(m, libs, ids)
    for appid in ids:
        try:
            out.append(_leftover(ctx, appid, m, libs))
        except WriteRefused:
            continue
    return out


def _remove_records(ctx, appid):
    log = []
    for p in (state.game_path(ctx.paths, appid), state.conf_path(ctx.paths, appid), verify.run_path(ctx.paths, appid),
              verify.result_path(ctx.paths, appid), verify.start_path(ctx.paths, appid),
              overlay.config_path(ctx.paths, appid), verify.hook_log_path(ctx.paths, appid)):
        if os.path.exists(p):
            os.unlink(p)
            log.append("removed " + p)
    return log


def _steam_restore(st, current_options, current_tool):
    """The wrapper's words out first, then the plugin's driver choice (a hand-written one it replaced back)."""
    options, compat, drv = st.get("options") or {}, st.get("compat"), st.get("driver")
    owned = options.get("original") is not None or options.get("added")
    if ((owned or drv) and current_options is None) or (compat and current_tool is None):
        raise WriteRefused("Steam did not answer")
    reset = _restore(options, current_options) if owned else current_options
    if drv:
        try:
            reset = drivers.restore(reset, drv)
        except launchopts.EditError as e:
            raise WriteRefused(str(e))
    return {"options_reset": reset if owned or drv else None,
            "compat_reset": compat["previous"] if compat and current_tool == compat["set"] else None}


@locked
def forget_uninstalled(ctx: report.Context, appid: int, remove_folder: bool = False,
                       current_options: Optional[str] = None, current_tool: Optional[str] = None) -> Dict:
    """Return Steam edits first. Repeat with verified readbacks before forgetting the only undo record."""
    require_writes(ctx)
    appid = int(appid)
    m = installer.Manifest(ctx.paths.manifest)
    folder = _checked_leftover(ctx, appid, m)["folder"]
    if remove_folder and not folder:
        raise WriteRefused("no leftover game folder")
    edits = _steam_restore(state.load_game(ctx.paths, appid), current_options, current_tool)
    result = dict(edits, appid=appid, log=[], done=False)
    if edits["options_reset"] not in (None, current_options) or edits["compat_reset"] not in (None, current_tool):
        return result
    log = optiscaler.uninject(m, appid)
    if remove_folder:
        shutil.rmtree(folder)
        log.append("removed " + folder)
    libs = steam.library_paths(ctx.steam_root)
    log += installer.undo(m, match=lambda a: "/steamapps/compatdata/%d/" % appid in a["path"] and
                          steam.library_of(a["path"]) in libs)
    return dict(result, done=True, log=log + _remove_records(ctx, appid))


# --- return to stock while the panel can still reach Steam -----------------------------------------------------

def _steam_games(ctx, only: Optional[int] = None):
    for appid in state.game_ids(ctx.paths):
        if only is not None and appid != only:
            continue
        st = state.load_game(ctx.paths, appid)
        if _needs_options(ctx, st) or st.get("compat"):
            yield st


def _only(only_appid, values: Optional[Dict] = None) -> Optional[int]:
    """Remove changes for one game: its ID, and Steam values for no other game."""
    if only_appid is None:
        return None
    if type(only_appid) is not int or not 0 < only_appid <= 0xffffffff:
        raise ValueError("Invalid Steam app ID")
    if values and set(values) - {str(only_appid)}:
        raise WriteRefused("Only this game's Steam settings can be part of its removal")
    return only_appid


def _prefix_of(path: str) -> Optional[int]:
    match = _PREFIX.search(path)
    return int(match.group(1)) if match else None


def game_actions(ctx: report.Context, m: installer.Manifest, appid: int, st: Dict):
    """This game's own changes (game folder, its prefix outside the global mode) and its Proton's XMX setup when no
    one else uses it; and why the rest of its Proton's setup stays."""
    own, kept = [], []
    proton = st.get("proton_dir")
    users = []
    if proton:
        if globalmode.load_config(globalmode.Files(ctx.paths))["enabled"]:
            users.append("Game Mode")
        for other in state.game_ids(ctx.paths):
            o = state.load_game(ctx.paths, other) if other != appid else None
            if o and o["settings"]["xmx"] and (not o.get("proton_dir") or o["proton_dir"] == proton):
                users.append(o.get("name") or str(other))
    for a in m.actions:
        sc = a["scope"]
        if sc == optiscaler.scope(appid) or (sc not in (globalmode.SCOPE, proton) and not sc.startswith("inject:")
                                            and _prefix_of(a["path"]) == appid):
            own.append(a)
        elif proton and sc == proton:
            if users:
                if a["kind"] in ("replace", "hook"):
                    kept.append("%s: %s (used by %s)" % (os.path.basename(proton), os.path.basename(a["path"]),
                                                          ", ".join(users)))
            else:
                own.append(a)
    return own, kept


@locked
def remove_everything_plan(ctx: report.Context, current: Optional[Dict] = None,
                           only_appid: Optional[int] = None) -> Dict:
    """First list the Steam fields to read, then produce exact edits from those reads. only_appid: this game's
    changes only (no global, package or tool steps)."""
    require_writes(ctx)
    only = _only(only_appid, current)
    m = installer.Manifest(ctx.paths.manifest)
    if only is None:
        _check_libraries(ctx, m.actions)
    else:
        st = state.load_game(ctx.paths, only)
        own = game_actions(ctx, m, only, st)[0]
        if not own and only not in state.game_ids(ctx.paths):
            raise WriteRefused("No changes to remove for this game")
        _check_libraries(ctx, own)
    steps = []
    names = _names(ctx)
    for st in _steam_games(ctx, only):
        appid = st["appid"]
        step = {"step": "game", "appid": appid, "name": names.get(appid) or st.get("name") or str(appid),
                "updated": st.get("updated"), "needs_options": _needs_options(ctx, st), "needs_tool": bool(st.get("compat"))}
        if current is not None:
            values = current.get(str(appid)) or {}
            options = values.get("options")
            if step["needs_options"] and not isinstance(options, str):
                raise WriteRefused("Steam did not answer for " + step["name"])
            step.update(_steam_restore(st, options, values.get("tool")))
            if step["options_reset"] is None and options and launchopts.has_wrapper(options):
                raise WriteRefused("Remove the manually added decky-xess-run in Steam for " + step["name"])
        steps.append(step)
    if only is None:
        steps.extend({"step": name} for name in ("global_off", "remove_package", "remove_tools"))
    return {"steps": steps}


def _unconfirmed(ctx, confirmed, only: Optional[int] = None):
    left = []
    for st in _steam_games(ctx, only):
        appid = st["appid"]
        read = confirmed.get(str(appid))
        if not isinstance(read, dict) or read.get("updated") != st.get("updated"):
            left.append(appid)
            continue
        options, tool = read.get("options"), read.get("tool")
        if _needs_options(ctx, st) and (not isinstance(options, str) or launchopts.has_wrapper(options)):
            left.append(appid)
            continue
        if st.get("compat") and not isinstance(tool, str):
            left.append(appid)
            continue
        edits = _steam_restore(st, options, tool)
        if edits["options_reset"] not in (None, options) or edits["compat_reset"] not in (None, tool):
            left.append(appid)
    return left


def remove_everything_finish(ctx: report.Context, confirmed: Dict, runner=None, only_appid: Optional[int] = None) -> Dict:
    """Keep the wrapper and all undo records until Steam is clear, including across the systemctl wait."""
    if only_appid is not None:
        return _remove_game_changes(ctx, confirmed, only_appid)
    f = globalmode.Files(ctx.paths)
    result = {"ok": False, "left": [], "log": [], "restart_needed": False}

    def ready():
        require_writes(ctx)
        left = _unconfirmed(ctx, confirmed)
        if left:
            result.update(left=left, error="Steam restore unconfirmed: " + ", ".join(map(str, left)))
            return False
        _check_libraries(ctx, installer.Manifest(ctx.paths.manifest).actions)
        return True

    with state_lock(ctx.paths):
        if not ready():
            return result
        units = (f.dropin, f.path_unit, f.service_unit)
        active = globalmode.load_config(f)["enabled"] or any(os.path.exists(p) for p in units)
        result["restart_needed"] = globalmode.status(f, session.steam_environ(ctx.proc))["active"]
    if active:
        off = globalmode.disable(f, ctx.steam_root, forget_driver=True, **({"runner": runner} if runner else {}))
        result.update(global_change=off, restart_needed=True)
        if not off["ok"]:
            return dict(result, error=off["error"])
    with state_lock(ctx.paths):
        if not ready():
            return result
        if globalmode.load_config(f)["enabled"]:
            raise WriteRefused("Global mode was switched on again; retry removal")
        m = installer.Manifest(ctx.paths.manifest)
        ids = _record_ids(ctx, m)
        log = installer.remove_package(ctx.paths, m)
        for appid in ids:
            log += _remove_records(ctx, appid)
        for path in (os.path.join(ctx.paths.base, "tools"), f.run):
            if os.path.isdir(path):
                shutil.rmtree(path)
                log.append("removed " + path)
        for path in (f.config, m.path, m.path + ".bak"):
            if os.path.isfile(path):
                os.unlink(path)
                log.append("removed " + path)
        return dict(result, ok=True, log=log)


@locked
def _remove_game_changes(ctx: report.Context, confirmed: Dict, only_appid: int) -> Dict:
    """Remove changes for this game: once Steam's launch options and Proton read back as restored, the game folder's
    files, its prefix's and its Proton's (when no one else uses them) and the plugin's settings for it. Shared
    downloads, the session and the run history stay; a file changed since stays, with its backup."""
    result = {"ok": False, "left": [], "log": [], "kept": [], "restart_needed": False}
    require_writes(ctx)
    appid = _only(only_appid, confirmed)
    left = _unconfirmed(ctx, confirmed, appid)
    if left:
        return dict(result, left=left, error="Steam restore unconfirmed: " + ", ".join(map(str, left)))
    m = installer.Manifest(ctx.paths.manifest)
    st = state.load_game(ctx.paths, appid)
    own, kept = game_actions(ctx, m, appid, st)
    if not own and appid not in state.game_ids(ctx.paths):
        raise WriteRefused("No changes to remove for this game")
    _check_libraries(ctx, own)
    ids = {id(a) for a in own}
    # an added file changed since (another tool, the player) stays where it is
    kept += ["kept %s (changed since)" % a["path"] for a in own if a["kind"] == "create" and not a.get("owned")
             and a.get("sha256") and os.path.isfile(a["path"]) and not installer._same(a["path"], a["sha256"])]
    log = installer.undo(m, match=lambda a: id(a) in ids)
    kept += [line for line in log if line.startswith(("kept ", "library offline"))]
    for p in (state.game_path(ctx.paths, appid), state.conf_path(ctx.paths, appid), overlay.config_path(ctx.paths, appid)):
        if os.path.exists(p):
            os.unlink(p)
            log.append("removed " + p)
    return dict(result, ok=True, log=log, kept=kept)
