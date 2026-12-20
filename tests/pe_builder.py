"""Builds small synthetic PE files with a version resource, for the tests (no real Windows binaries)."""

import struct
from typing import Optional


def _version_blob(file_version: str, product_version: str) -> bytes:
    def ms_ls(v: str):
        a, b, c, d = (int(x) for x in v.split("."))
        return (a << 16) | b, (c << 16) | d

    fms, fls = ms_ls(file_version)
    pms, pls = ms_ls(product_version)
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x00010000, fms, fls, pms, pls, 0x3F, 0, 0x40004, 2, 0, 0, 0)
    key = "VS_VERSION_INFO\0".encode("utf-16-le")
    head = struct.pack("<HHH", 0, len(fixed), 0) + key
    head += b"\0" * ((4 - len(head) % 4) % 4)
    blob = head + fixed
    return struct.pack("<H", len(blob)) + blob[2:]


def _resource_section(blob: bytes, rva: int, named_type: bool = False) -> bytes:
    def directory(entry_id: int, target: int) -> bytes:
        return struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", entry_id, target)

    type_id = 0x80000000 | 0x200 if named_type else 16   # a named type: the tree walk does not take it
    data = directory(type_id, 0x80000000 | 24)
    data += directory(1, 0x80000000 | 48)
    data += directory(1033, 72)
    data += struct.pack("<IIII", rva + 88, len(blob), 0, 0)
    assert len(data) == 88
    return data + blob


def build_pe(file_version: Optional[str] = "1.2.3.4", product_version: Optional[str] = None, pe32: bool = False,
             named_type: bool = False, extra: bytes = b"") -> bytes:
    """A PE32+ (or PE32) image with one .rsrc section; file_version None: no resources at all."""
    rva = 0x1000
    if file_version is not None:
        rsrc = _resource_section(_version_blob(file_version, product_version or file_version), rva, named_type)
    else:
        rsrc = b""
    opt_size = 224 if pe32 else 240
    e_lfanew = 0x80
    dos = b"MZ" + b"\0" * 58 + struct.pack("<I", e_lfanew)
    dos += b"\0" * (e_lfanew - len(dos))
    coff = struct.pack("<HHIIIHH", 0x14C if pe32 else 0x8664, 1, 0, 0, 0, opt_size, 0x2022)
    opt = bytearray(opt_size)
    struct.pack_into("<H", opt, 0, 0x10B if pe32 else 0x20B)
    nrva_off, dd_off = (92, 96) if pe32 else (108, 112)
    struct.pack_into("<I", opt, nrva_off, 16)
    if rsrc:
        struct.pack_into("<II", opt, dd_off + 16, rva, len(rsrc))
    raw_size = (len(rsrc) + 0x1FF) & ~0x1FF
    section = b".rsrc\0\0\0" + struct.pack("<IIIIIIHHI", len(rsrc), rva, raw_size, 0x400, 0, 0, 0, 0, 0x40000040)
    head = dos + b"PE\0\0" + coff + bytes(opt) + section
    head += b"\0" * (0x400 - len(head))
    return head + rsrc + b"\0" * (raw_size - len(rsrc)) + extra


def write_pe(path, file_version: Optional[str] = "1.2.3.4", **kw) -> None:
    import os
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "wb") as f:
        f.write(build_pe(file_version, **kw))
