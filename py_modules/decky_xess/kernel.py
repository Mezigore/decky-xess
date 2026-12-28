"""Whether the Intel GPU driver (xe) reset the GPU for a game during one run, from the kernel's journal.

What the Atlas logged when Alone in the Dark (2024) hung the GPU on Mesa 26.3.2 (2026-12-28):

    xe 0000:00:02.0: [drm] Tile0: GT0: Engine reset: engine_class=rcs, logical_mask: 0x1, guc_id=40, state=0x209
    xe 0000:00:02.0: [drm] Tile0: GT0: Timedout job: seqno=4769, lrc_seqno=4769, guc_id=40, flags=0x0 in AloneInTheDark- [129941]

The timed-out job names the process: its comm (cut to 15 characters by Linux) and its Linux PID, not the game's
process ID inside Wine. One reset can be followed by several timed-out jobs."""

import os
import re
from typing import Callable, Dict, Iterable, List, Optional, Union

from .sysutil import run

COMM_LEN = 15          # TASK_COMM_LEN - 1
AFTER_EXIT = 60        # a reset logged as the game goes down is still this run's
NEAR = 10              # seconds between a reset and its timed-out job
MAX_LINES = 8
READ_LIMIT = 5000

_TIMEOUT = re.compile(r"\bxe (?P<dev>[0-9a-fA-F:.]+): \[drm\] (?:.*?: )?Timedout job: (?P<rest>.*?)"
                      r" in (?P<comm>.{1,%d}) \[(?P<pid>\d+)\]\s*$" % COMM_LEN)
_RESET = re.compile(r"\bxe (?P<dev>[0-9a-fA-F:.]+): \[drm\] (?:.*?: )?Engine reset: (?P<rest>.*)$")
_GUC = re.compile(r"\bguc_id=(\d+)")


def comm_of(exe: str) -> str:
    """The comm Linux gives a process started from this executable name (Wine keeps the Windows file name)."""
    name = exe.replace("\\", "/").rsplit("/", 1)[-1]
    return name[:COMM_LEN]


def read_journal(start: float, end: float, runner=run) -> Optional[List[str]]:
    """The current boot's kernel lines between start and end (journalctl -o short-unix), None when unreadable."""
    rc, out = runner(["journalctl", "-k", "-b", "--no-pager", "-o", "short-unix", "-n", str(READ_LIMIT),
                      "--since", "@%d" % int(start), "--until", "@%d" % (int(end) + 1)], timeout=5)
    if rc != 0:
        return None
    return [ln for ln in out.splitlines() if ln and not ln.startswith("-- ")]


def _parse(line: str) -> Optional[Dict]:
    head, _, msg = line.partition(" ")
    try:
        t = float(head)
    except ValueError:
        return None
    m = _TIMEOUT.search(msg)
    if m:
        guc = _GUC.search(m["rest"])
        return {"kind": "timeout", "time": t, "dev": m["dev"], "guc": guc and guc[1], "comm": m["comm"],
                "pid": int(m["pid"]), "line": line}
    m = _RESET.search(msg)
    if m:
        guc = _GUC.search(m["rest"])
        return {"kind": "reset", "time": t, "dev": m["dev"], "guc": guc and guc[1], "line": line}
    return None


def _reset_for(t: Dict, resets: List[Dict]) -> Optional[Dict]:
    near = [r for r in resets if r["dev"] == t["dev"] and abs(r["time"] - t["time"]) <= NEAR]
    if t["guc"]:
        same = [r for r in near if r["guc"] in (None, t["guc"])]
        near = same
    return min(near, key=lambda r: abs(r["time"] - t["time"])) if near else None


def check(start: Optional[float], end: Optional[float], pids: Iterable[int] = (), comms: Iterable[str] = (),
          exes: Union[Iterable[str], Callable[[], Iterable[str]]] = (),
          reader: Callable[[float, float], Optional[List[str]]] = read_journal) -> Dict:
    """{"gpu_check": matched/clear/unavailable/ambiguous/not_checked, "gpu_hang": {"time", "lines"} or None}.

    pids: the Linux PIDs seen running the game; comms: their comm names; exes: the game's executable names, for a
    run whose processes were not seen. A timed-out job counts for the game when its PID is the game's, else when
    its comm is the game's only, and a reset on the same device (same GuC context when both name one) goes with it.
    A comm another of the run's processes or another of the game's executables shares is ambiguous."""
    if not start or not end or end < start:
        return {"gpu_check": "not_checked", "gpu_hang": None}
    try:
        lines = reader(start, end + AFTER_EXIT)
    except Exception:
        lines = None
    if lines is None:
        return {"gpu_check": "unavailable", "gpu_hang": None}
    events = [e for e in (_parse(ln) for ln in lines) if e and start <= e["time"] <= end + AFTER_EXIT]
    resets = [e for e in events if e["kind"] == "reset"]
    timeouts = [e for e in events if e["kind"] == "timeout"]
    pids = {int(p) for p in pids}
    known = {c[:COMM_LEN] for c in comms if c}
    names: Optional[Dict[str, set]] = None

    def by_comm() -> Dict[str, set]:
        nonlocal names
        if names is None:
            names = {}
            for exe in (exes() if callable(exes) else exes):
                if exe:
                    names.setdefault(comm_of(exe), set()).add(exe.lower())
        return names

    matched, by_name, unsure = [], [], False
    for t in timeouts:
        if t["pid"] in pids:
            matched.append(t)
        elif t["comm"] in known:
            unsure = True      # the game's name, another process: a second instance, or something else
        elif not known and t["comm"] in by_comm():
            # the game's own process was not seen: its executable's name alone
            if len(by_comm()[t["comm"]]) > 1:
                unsure = True  # two of the game's executables cut to the same 15 characters
            else:
                by_name.append(t)
    if len({t["pid"] for t in by_name}) > 1:
        unsure, by_name = True, []
    matched += by_name
    hangs = [(t, _reset_for(t, resets)) for t in matched]
    paired = [(t, r) for t, r in hangs if r]
    if not paired:
        return {"gpu_check": "ambiguous" if unsure or hangs else "clear", "gpu_hang": None}
    first = min(t["time"] for t, _r in paired)
    keep: List[str] = []
    for t, r in sorted(paired, key=lambda p: p[0]["time"]):
        for ln in (r["line"], t["line"]):
            if ln not in keep:
                keep.append(ln)
    return {"gpu_check": "matched", "gpu_hang": {"time": first, "lines": keep[:MAX_LINES]}}


# --- the game's processes while it runs -----------------------------------------------------------------------------

def game_processes(proc: str, install_path: str, exes: Iterable[str] = ()) -> Dict[int, Optional[str]]:
    """PID -> comm of the processes whose command line names the game's folder or one of its executables. Wine
    puts the Windows path in argv[0] (Z:\\home\\...\\Game.exe); only such a process keeps its comm (Proton's
    launcher, the reaper and the plugin's wrapper also name the folder, with their own generic names)."""
    root = install_path.rstrip("/").replace("\\", "/").lower()
    want = {e.lower() for e in exes if e}
    out: Dict[int, Optional[str]] = {}
    try:
        entries = os.listdir(proc)
    except OSError:
        return out
    for e in entries:
        if not e.isdigit():
            continue
        try:
            with open(os.path.join(proc, e, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace").replace("\\", "/").lower() for a in f.read(8192).split(b"\0")]
            if not argv or not argv[0]:
                continue
            argv0 = argv[0]
            wine = argv0.endswith(".exe")
            if not (any(root and (root + "/" in a or a.endswith(root)) for a in argv) or
                    (wine and argv0.rsplit("/", 1)[-1] in want)):
                continue
            comm = None
            if wine:
                with open(os.path.join(proc, e, "comm"), encoding="utf-8", errors="replace") as f:
                    comm = f.read().strip() or None
            out[int(e)] = comm
        except OSError:
            continue
    return out
