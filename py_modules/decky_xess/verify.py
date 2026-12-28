"""Whether XeSS ran on the XMX units in a game's last run.

The signs (xess-xmx-linux, docs/troubleshooting.md): the layer writes drive_c/igdext_kernels/anv_canary in the
prefix when it answers the shim's self-test; compile_failed.txt there means the kernels did not compile and XeSS
falls back to DP4a; the Proton hook logs to ~/.cache/xess-xmx/hook-<appid>.log; xmx-stock.sh prints a line
"xess-xmx: xmx-stock: ..." on stderr (the journal in Steam's session)."""

import json
import os
import time
from typing import Callable, Dict, List, Optional

from .package import Paths
from .state import read_conf
from .sysutil import atomic_write, mtime, run


def run_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.runs, "%d.run" % int(appid))


def result_path(paths: Paths, appid: int) -> str:
    return os.path.join(paths.runs, "%d.result.json" % int(appid))


def start_path(paths: Paths, appid: int) -> str:
    """The plugin's snapshot of a run at Steam's start notification (runs.launch_check)."""
    return os.path.join(paths.runs, "%d.start.json" % int(appid))


# RunEvidence of the panel's contract: what a result file from before it lacks reads as unknown, never invented
EVIDENCE = {"start": None, "end": None, "time": None, "driver": None, "planned_api": None, "api": None,
            "gpu_check": "not_checked", "gpu_hang": None, "fallback": None, "used": None}
GPU_CHECKS = ("matched", "clear", "unavailable", "ambiguous", "not_checked")


def normalize(run: Dict) -> Dict:
    """A run record with every RunEvidence field (older result files and the wrapper's records have only some)."""
    out = dict(EVIDENCE, **run)
    if out["gpu_check"] not in GPU_CHECKS:
        out["gpu_check"] = "not_checked"
    hang = out["gpu_hang"]
    if not (isinstance(hang, dict) and isinstance(hang.get("time"), (int, float))) or out["gpu_check"] != "matched":
        out["gpu_hang"] = None
        if out["gpu_check"] == "matched":
            out["gpu_check"] = "not_checked"
    if out["used"] is not None and not isinstance(out["used"], bool):
        out["used"] = None
    if not isinstance(out["fallback"], dict):
        out["fallback"] = None
    return out


def saved_result(paths: Paths, appid: int) -> Dict:
    try:
        with open(result_path(paths, appid), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("appid") == appid and isinstance(data.get("time"), (float, int)):
            return normalize(data)
    except (OSError, ValueError):
        pass
    return {}


def save_result(paths: Paths, result: Dict) -> None:
    atomic_write(result_path(paths, result["appid"]), json.dumps(result, indent=2) + "\n", 0o600)


def hook_log_path(paths: Paths, appid: int) -> str:
    """The Proton hook's log of xess-xmx-linux for the game (what it changed at each start)."""
    return os.path.join(paths.cache, "hook-%d.log" % int(appid))


def _last_line(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 4096))
            lines = [ln for ln in f.read().decode("utf-8", "replace").splitlines() if ln.strip()]
        return lines[-1] if lines else None
    except OSError:
        return None


def _when(t: Optional[float]) -> Optional[str]:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) if t else None


def last_run(appid: int, compatdata: Optional[str], paths: Paths,
             journal: Optional[Callable[[float], List[str]]] = None, since: Optional[float] = None) -> Dict:
    """since: the start of a run the wrapper did not note (a game without it, in the global mode)."""
    rec = read_conf(run_path(paths, appid))
    start: Optional[float] = None
    try:
        start = float(rec["START"]) if rec.get("START") else None
    except ValueError:
        start = None
    if since is None:
        saved = saved_result(paths, appid)
        # START has only whole seconds. A second launch can replace the wrapper record in the same second.
        if saved and (start is None or int(saved["time"]) > start or
                      (int(saved["time"]) == start and saved["time"] >= (mtime(run_path(paths, appid)) or 0))):
            if journal and saved.get("start") and not saved.get("journal"):
                saved["journal"] = _journal(journal, saved["start"])
            return saved
    elif start is None or start < since - 5:
        start, rec = since, {}
    kdir = os.path.join(compatdata, "pfx", "drive_c", "igdext_kernels") if compatdata else None
    canary = mtime(os.path.join(kdir, "anv_canary")) if kdir else None
    failed = [n for n in ("compile_failed.txt", "compile_failed_heap.txt")
              if kdir and os.path.isfile(os.path.join(kdir, n)) and
              (not start or (mtime(os.path.join(kdir, n)) or 0) >= start)]
    hook = hook_log_path(paths, appid)
    hook_t = mtime(hook)
    out = {
        "start": start, "start_text": _when(start), "result": rec.get("RESULT"),
        "canary": canary, "canary_text": _when(canary), "compile_failed": failed,
        "hook_log": hook if hook_t else None, "hook_log_text": _when(hook_t),
        "hook_last": _last_line(hook) if hook_t else None, "journal": [],
    }
    result = rec.get("RESULT") or ""
    if start and result.startswith("refused"):
        out["status"], out["text"] = "refused", "did not start: " + result.partition(":")[2].strip()
    elif start and result.startswith("unchanged"):
        out["status"], out["text"] = "unchanged", "started unchanged: " + result.partition(":")[2].strip()
    elif failed:
        out["status"], out["text"] = "compile_failed", "kernels did not compile (%s): XeSS on DP4a" % failed[0]
    elif start and canary and canary >= start:
        out["status"], out["text"] = "xmx", "XMX check passed (the layer answered XeSS's self-test %s)" % _when(canary)
    elif start:
        out["status"], out["text"] = "no_canary", ("no XMX self-test since the launch at %s: XeSS ran on DP4a "
                                                   "or the game did not start XeSS" % _when(start))
    elif canary:
        out["status"], out["text"] = "xmx_other", "XMX self-test answered %s (a run not started by the plugin)" \
            % _when(canary)
    else:
        out["status"], out["text"] = "never", "no run with the layer yet"
    if journal and start:
        out["journal"] = _journal(journal, start)
    return normalize(out)


def _journal(journal, start):
    try:
        return journal(start)
    except Exception:   # the journal is a hint only
        return []


def journal_lines(since: float, limit: int = 5) -> List[str]:
    """xmx-stock.sh's and decky-xess-run's lines since the launch, from the user's journal, else the system's."""
    for scope in (["--user"], []):
        rc, out = run(["journalctl", *scope, "--no-pager", "-o", "cat", "--since", "@%d" % int(since),
                       "-g", "xess-xmx: xmx-stock:|decky-xess:", "-n", str(limit)], timeout=5)
        lines = [ln for ln in out.splitlines() if "xess-xmx" in ln or "decky-xess" in ln]
        if rc == 0 and lines:
            return lines[-limit:]
    return []
