import json
import os
import shutil
import struct
import sys
from typing import Optional

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "py_modules"))
sys.path.insert(0, HERE)

from pe_builder import write_pe  # noqa: E402
from decky_xess.package import PACKAGE  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "steam")


def elf_header(machine: int = 62, cls: int = 2) -> bytes:
    """The first 20 bytes of a little-endian ELF shared object (62: x86-64)."""
    return b"\x7fELF" + bytes([cls, 1, 1]) + b"\0" * 9 + struct.pack("<HH", 3, machine)


class Tree:
    """A copy of tests/fixtures/steam with absolute paths filled in, the games' DLLs, and helpers for drivers,
    sysfs and an unpacked package."""

    def __init__(self, root: str):
        self.root = root
        self.home = os.path.join(root, "home")
        self.steam = os.path.join(self.home, ".local", "share", "Steam")
        self.sdcard = os.path.join(root, "sdcard")
        self.common = os.path.join(self.steam, "steamapps", "common")
        self.proton = os.path.join(self.common, "Proton - Experimental")

    def compatdata(self, appid: int, sd: bool = False) -> str:
        return os.path.join(self.sdcard if sd else self.steam, "steamapps", "compatdata", str(appid))

    def icd(self, name: str, lib_rel: str, mesa: str = "Mesa 26.3.2", where: str = "icd.d", arch: str = "64") -> str:
        """An ICD manifest and a fake driver library holding Mesa's version string."""
        d = os.path.join(self.root, where)
        os.makedirs(d, exist_ok=True)
        lib = os.path.join(self.root, lib_rel)
        os.makedirs(os.path.dirname(lib), exist_ok=True)
        with open(lib, "wb") as f:
            f.write(elf_header() + os.urandom(256) + b"\0" + mesa.encode() + b"\0" + b"\0" * 64)
        path = os.path.join(d, name)
        with open(path, "w") as f:
            json.dump({"ICD": {"api_version": "1.4.335", "library_arch": arch, "library_path": lib},
                       "file_format_version": "1.0.1"}, f)
        return path

    def sysfs(self, device: str = "0xb082", vendor: str = "0x8086") -> str:
        drm = os.path.join(self.root, "sys", "class", "drm")
        for card in ("card1",):
            d = os.path.join(drm, card, "device")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "vendor"), "w") as f:
                f.write(vendor + "\n")
            with open(os.path.join(d, "device"), "w") as f:
                f.write(device + "\n")
        os.makedirs(os.path.join(drm, "card1-eDP-1", "device"), exist_ok=True)   # a connector: skipped
        return drm

    def package(self, base: str, gpu_ids: str = "xe3 0xb082\nxe2 0x64a0\n", compiler: bool = True,
                top: str = PACKAGE["top"], stable: Optional[str] = None) -> str:
        """An unpacked xess-xmx-linux with the files the plugin checks (contents are stand-ins). stable: a Mesa
        version string for its unpatched driver build lib/mesa-<PACKAGE["stable"]>/ (default: none)."""
        pkg = os.path.join(base, top)
        if stable:
            lib = os.path.join(pkg, "lib", "mesa-" + PACKAGE["stable"], "libvulkan_intel.so")
            os.makedirs(os.path.dirname(lib), exist_ok=True)
            with open(lib, "wb") as f:
                f.write(elf_header() + b"\0" + stable.encode() + b"\0")
        files = {
            "xmx-stock.sh": "#!/bin/bash\nexec \"$@\"\n",
            "layer/libVkLayer_xess_xmx.so": "layer",
            "layer/VkLayer_xess_xmx.json": "{}",
            "layer/gpu-ids.txt": "# test list\n" + gpu_ids,
            "igdext64.dll": "MZ shim IGDEXT_TRACE",
            "ControlLib.dll": "MZ controllib XESS_FG_LOG",
            "tools/proton-hook.py": "# hook\n",
            "tools/cm-compile.sh": "#!/bin/bash\n",
            "xess/VERSION": "v3.0.2\n",
            # the SDK's four runtime libraries (tools/get-xess.sh)
            "xess/libxess.dll": "MZ xess", "xess/libxess_dx11.dll": "MZ xess dx11", "xess/libxess_fg.dll": "MZ fg",
            "xess/libxell.dll": "MZ xell",
        }
        for rel, text in files.items():
            p = os.path.join(pkg, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        os.chmod(os.path.join(pkg, "xmx-stock.sh"), 0o755)
        if compiler:
            # the names on the Atlas's 20261219 install (2026-12-28)
            p = os.path.join(pkg, "igc", "neo", "bin", "ocloc-25.18.1")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(p, 0o755)
            lib = os.path.join(pkg, "igc", "igc", "local", "lib")
            os.makedirs(lib, exist_ok=True)
            with open(os.path.join(lib, "libigc.so.2.10.10+18926"), "wb") as f:
                f.write(b"\x7fELF igc")
            os.symlink("libigc.so.2.10.10+18926", os.path.join(lib, "libigc.so.2"))
        return pkg


def make_tree(root: str) -> Tree:
    shutil.copytree(FIXTURES, root, dirs_exist_ok=True)
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.endswith((".vdf", ".acf")) or fn == "config_info":
                p = os.path.join(dirpath, fn)
                with open(p) as f:
                    text = f.read()
                with open(p, "w") as f:
                    f.write(text.replace("@ROOT@", root))
    t = Tree(root)
    cp = os.path.join(t.common, "Cyberpunk 2077", "bin", "x64")
    write_pe(os.path.join(cp, "libxess.dll"), "2.0.1.41")
    write_pe(os.path.join(cp, "nvngx_dlss.dll"), "3.7.10.0")
    write_pe(os.path.join(cp, "amd_fidelityfx_dx12.dll"), "1.0.1.0")
    pt = os.path.join(t.common, "APlagueTaleRequiem", "x64")
    write_pe(os.path.join(pt, "nvngx_dlss.dll"), "3.1.1.0", pe32=False)
    write_pe(os.path.join(pt, "ffx_fsr2_api_x64.dll"), "2.1.2.0", pe32=True)
    write_pe(os.path.join(t.sdcard, "steamapps", "common", "ExampleArena", "Binaries", "Win64", "libxess.dll"),
             "1.3.0.0")
    write_pe(os.path.join(t.proton, "files", "lib", "wine", "igdext", "x86_64-windows", "igdext64.dll"), "1.0.0.0")
    return t


@pytest.fixture
def tree(tmp_path):
    return make_tree(str(tmp_path))
