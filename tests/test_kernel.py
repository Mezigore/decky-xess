"""The kernel check: a GPU reset of the Intel driver linked to one run of one game, from the journal's lines."""

import pytest

from decky_xess import kernel

# Alone in the Dark (2024) on the Atlas, Mesa 26.3.2, 2026-12-28 17:22:13 (journalctl -k -o short-unix)
RESET = ("xe 0000:00:02.0: [drm] Tile0: GT0: Engine reset: engine_class=rcs, logical_mask: 0x1, guc_id=40, "
         "state=0x209")
TIMEOUT = ("xe 0000:00:02.0: [drm] Tile0: GT0: Timedout job: seqno=4769, lrc_seqno=4769, guc_id=40, flags=0x0 in "
           "AloneInTheDark- [129941]")
# Ghostrunner 2, the same day: another game, another process
GHOSTRUNNER = ("xe 0000:00:02.0: [drm] Tile0: GT0: Timedout job: seqno=812, lrc_seqno=812, guc_id=12, flags=0x80 in "
               "Ghostrunner2-Wi [44695]")
GHOST_RESET = ("xe 0000:00:02.0: [drm] Tile0: GT0: Engine reset: engine_class=rcs, logical_mask: 0x1, guc_id=12, "
               "state=0x209")

START, HANG, END = 1798480740.0, 1798480933.5, 1798480990.0   # 17:19, 17:22:13, 17:23
EXE = "AloneInTheDark-Win64-Shipping.exe"


def line(t, msg, host="bazzite"):
    return "%.6f %s kernel: %s" % (t, host, msg)


def journal(*lines):
    calls = []

    def read(start, end):
        calls.append((start, end))
        return list(lines)
    read.calls = calls
    return read


HUNG = journal(line(HANG, RESET), line(HANG + 0.001, TIMEOUT), line(HANG + 0.002, TIMEOUT.replace("4769", "4770")))


def test_comm_is_cut_like_linux():
    assert kernel.comm_of(EXE) == "AloneInTheDark-"
    assert kernel.comm_of("Z:\\Games\\Ghostrunner2\\Ghostrunner2-Win64-Shipping.exe") == "Ghostrunner2-Wi"
    assert kernel.comm_of("game.exe") == "game.exe"


def test_matched_by_pid():
    out = kernel.check(START, END, pids=[129941], comms=["AloneInTheDark-"], reader=HUNG)
    assert out["gpu_check"] == "matched"
    assert out["gpu_hang"]["time"] == pytest.approx(HANG + 0.001)    # the timed-out job, not the exit
    # the reset and its timed-out jobs only, in order
    assert out["gpu_hang"]["lines"] == [line(HANG, RESET), line(HANG + 0.001, TIMEOUT),
                                        line(HANG + 0.002, TIMEOUT.replace("4769", "4770"))]
    # a bounded read of this run, with time for a reset logged as the game goes down
    assert HUNG.calls[-1] == (START, END + kernel.AFTER_EXIT)


def test_matched_by_comm_when_the_game_was_not_seen():
    out = kernel.check(START, END, exes=[EXE, "UnrealCEFSubProcess.exe"], reader=HUNG)
    assert out["gpu_check"] == "matched" and out["gpu_hang"]["time"] == pytest.approx(HANG + 0.001)
    # only the launcher was seen (no Wine comm): the executable's name still links it
    out = kernel.check(START, END, pids=[5000], comms=[], exes=lambda: [EXE], reader=HUNG)
    assert out["gpu_check"] == "matched"


def test_another_game_is_not_this_one():
    other = journal(line(HANG, GHOST_RESET), line(HANG + 0.001, GHOSTRUNNER))
    assert kernel.check(START, END, pids=[129941], comms=["AloneInTheDark-"], reader=other) == \
        {"gpu_check": "clear", "gpu_hang": None}
    assert kernel.check(START, END, exes=[EXE], reader=other)["gpu_check"] == "clear"


def test_a_reset_alone_is_no_hang():
    assert kernel.check(START, END, pids=[129941], reader=journal(line(HANG, RESET))) == \
        {"gpu_check": "clear", "gpu_hang": None}


def test_a_timeout_without_its_reset_is_not_linked():
    out = kernel.check(START, END, pids=[129941], reader=journal(line(HANG, TIMEOUT)))
    assert out == {"gpu_check": "ambiguous", "gpu_hang": None}
    # a reset on another device, or far from the job, doesn't go with it
    far = journal(line(HANG - 60, RESET), line(HANG, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=far)["gpu_check"] == "ambiguous"
    other_dev = journal(line(HANG, RESET.replace("0000:00:02.0", "0000:03:00.0")), line(HANG, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=other_dev)["gpu_check"] == "ambiguous"
    other_guc = journal(line(HANG, RESET.replace("guc_id=40", "guc_id=41")), line(HANG, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=other_guc)["gpu_check"] == "ambiguous"


def test_outside_the_run():
    before = journal(line(START - 30, RESET), line(START - 30, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=before)["gpu_check"] == "clear"
    after = journal(line(END + kernel.AFTER_EXIT + 5, RESET), line(END + kernel.AFTER_EXIT + 5, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=after)["gpu_check"] == "clear"
    # the final reset as the game exits is still this run's
    exit_ = journal(line(END + 3, RESET), line(END + 3, TIMEOUT))
    assert kernel.check(START, END, pids=[129941], reader=exit_)["gpu_check"] == "matched"


def test_journal_unreadable_is_unavailable_not_clear():
    assert kernel.check(START, END, pids=[129941], reader=lambda s, e: None) == \
        {"gpu_check": "unavailable", "gpu_hang": None}

    def broken(start, end):
        raise OSError("journalctl not found")
    assert kernel.check(START, END, pids=[129941], reader=broken)["gpu_check"] == "unavailable"
    # journalctl failing (no permission, a timeout): its exit status decides
    assert kernel.read_journal(START, END, runner=lambda cmd, timeout: (1, "Permission denied")) is None
    cmd = []
    lines = kernel.read_journal(START, END, runner=lambda c, timeout: cmd.extend(c) or
                                (0, "-- No entries --\n" + line(HANG, RESET) + "\n"))
    assert lines == [line(HANG, RESET)]
    assert cmd[:4] == ["journalctl", "-k", "-b", "--no-pager"] and "@%d" % START in cmd and "short-unix" in cmd


def test_not_checked_without_a_whole_run():
    assert kernel.check(None, END, reader=HUNG)["gpu_check"] == "not_checked"
    assert kernel.check(START, None, reader=HUNG)["gpu_check"] == "not_checked"


def test_ambiguous_names():
    # the game's name, another PID than the run's: a second instance or a stranger
    assert kernel.check(START, END, pids=[1], comms=["AloneInTheDark-"], reader=HUNG)["gpu_check"] == "ambiguous"
    # two of the game's executables cut to the same 15 characters
    assert kernel.check(START, END, exes=[EXE, "AloneInTheDark-Launcher.exe"], reader=HUNG)["gpu_check"] == \
        "ambiguous"
    # by name only, two different processes timed out
    two = journal(line(HANG, RESET), line(HANG, TIMEOUT), line(HANG + 1, TIMEOUT.replace("[129941]", "[130001]")))
    assert kernel.check(START, END, exes=[EXE], reader=two)["gpu_check"] == "ambiguous"
    # the PID decides even when another instance shows up too
    assert kernel.check(START, END, pids=[129941], comms=["AloneInTheDark-"], reader=two)["gpu_check"] == "matched"


def test_game_processes_from_proc(tmp_path):
    proc = tmp_path / "proc"
    root = "/home/david/.local/share/Steam/steamapps/common/Alone in the Dark"

    def task(pid, argv, comm):
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        (d / "comm").write_text(comm + "\n")
    # Wine's view of the game: the Windows path in argv[0]
    task(129941, ["Z:\\home\\david\\.local\\share\\Steam\\steamapps\\common\\Alone in the Dark\\AloneInTheDark\\"
                  "Binaries\\Win64\\" + EXE], "AloneInTheDark-")
    # Proton's launcher names the folder too, with a generic comm
    task(129900, ["python3", "/proton", "waitforexitandrun", root + "/AloneInTheDark.exe"], "python3")
    task(4000, ["C:\\windows\\system32\\services.exe"], "services.exe")
    task(4100, ["/usr/bin/steam"], "steam")
    task(4200, ["Z:" + root.replace("/", "\\") + " 2\\Game.exe"], "Game.exe")   # another game's folder
    (proc / "self").mkdir()
    assert kernel.game_processes(str(proc), root, [EXE]) == {129941: "AloneInTheDark-", 129900: None}
    assert kernel.game_processes(str(tmp_path / "missing"), root) == {}
