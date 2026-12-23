"""Run with the test environment. Cold = fresh plugin context, not flushed disk caches."""

import itertools
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import make_tree
from decky_xess import optiscaler, report, runs
from pe_builder import write_pe

APP = 1091500


def measure(root, fn, ctx, arg):
    scandir, walk = os.scandir, os.walk
    scans = walks = passes = 0

    def counted_scan(path):
        nonlocal scans, passes
        if path == root or path.startswith(root + os.sep):
            scans += 1
            passes += path == root
        return scandir(path)

    def counted_walk(path, *args, **kw):
        nonlocal walks
        walks += path == root
        return walk(path, *args, **kw)

    with patch.object(os, "scandir", counted_scan), patch.object(os, "walk", counted_walk):
        start = time.perf_counter()
        result = fn(ctx, APP, arg)
        ms = (time.perf_counter() - start) * 1000
    assert result.get("name") == "Cyberpunk 2077", result
    return f"{ms:8.2f} ms  passes={passes} walk={walks} scandir={scans}"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tree = make_tree(tmp)
        root = Path(tree.common) / "Cyberpunk 2077"
        write_pe(root / "bin/x64/Game.exe", extra=b"NVSDK_NGX_D3D12_Init")
        for parts in itertools.product("01234", repeat=4):
            folder = root.joinpath("assets", *parts)
            folder.mkdir(parents=True)
            for i in range(250):
                (folder / f"{i}.dat").touch()
        print(sum(len(d) + len(f) for _, d, f in os.walk(root)), "entries (game tree counts only)")
        icd = tree.icd("intel.json", "lib/libvulkan_intel.so")
        for fn, arg in ((report.game_report, ""), (runs.launch_check, ""), (runs.run_result, time.time())):
            optiscaler._scan_cache.clear()
            ctx = report.Context(tree.home, sys_drm=tree.sysfs(), system_icd=icd, proc=tmp + "/proc")
            tree.package(ctx.paths.pkg_root)
            for phase in ("cold", "warm"):
                print(fn.__name__, phase, measure(str(root), fn, ctx, arg), flush=True)


if __name__ == "__main__":
    main()
