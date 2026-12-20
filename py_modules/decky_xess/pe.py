"""File and product versions of Windows DLLs: VS_FIXEDFILEINFO from the PE file's version resource.

Only the headers and the resource section are read, never the whole file."""

import struct
from typing import List, Optional, Tuple

RT_VERSION = 16
FIXED_SIGNATURE = 0xFEEF04BD
_SIG_BYTES = struct.pack("<I", FIXED_SIGNATURE)
_KEY = "VS_VERSION_INFO".encode("utf-16-le")
_MAX_RSRC = 64 * 1024 * 1024


class _Section:
    __slots__ = ("vaddr", "vsize", "raw_size", "raw_ptr")

    def __init__(self, vaddr: int, vsize: int, raw_size: int, raw_ptr: int):
        self.vaddr, self.vsize, self.raw_size, self.raw_ptr = vaddr, vsize, raw_size, raw_ptr

    def contains(self, rva: int) -> bool:
        return self.vaddr <= rva < self.vaddr + max(self.vsize, self.raw_size)


def _u16(b: bytes, off: int) -> int:
    return struct.unpack_from("<H", b, off)[0]


def _u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def _headers(f) -> Optional[Tuple[int, int, List[_Section]]]:
    """(resource RVA, resource size, sections), or None for a file that is not a PE image."""
    head = f.read(4096)
    if len(head) < 64 or head[:2] != b"MZ":
        return None
    pe = _u32(head, 0x3C)
    if pe <= 0 or pe > 0x10000:
        return None
    if pe + 24 > len(head):
        f.seek(0)
        head = f.read(pe + 4096)
    if head[pe:pe + 4] != b"PE\0\0":
        return None
    coff = pe + 4
    nsec = _u16(head, coff + 2)
    opt_size = _u16(head, coff + 16)
    opt = coff + 20
    need = opt + opt_size + 40 * nsec
    if need > len(head):
        f.seek(0)
        head = f.read(need)
        if len(head) < need:
            return None
    magic = _u16(head, opt)
    if magic == 0x10B:
        nrva_off, dd_off = opt + 92, opt + 96
    elif magic == 0x20B:
        nrva_off, dd_off = opt + 108, opt + 112
    else:
        return None
    if _u32(head, nrva_off) <= 2 or dd_off + 24 > opt + opt_size:
        return None
    rsrc_rva, rsrc_size = struct.unpack_from("<II", head, dd_off + 16)
    sections = []
    for i in range(nsec):
        s = opt + opt_size + 40 * i
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", head, s + 8)
        sections.append(_Section(vaddr, vsize, raw_size, raw_ptr))
    return rsrc_rva, rsrc_size, sections


def _dir_entries(data: bytes, off: int) -> List[Tuple[int, int]]:
    """(name or id, offset-to-data) pairs of the resource directory at off."""
    if off + 16 > len(data):
        return []
    named, ids = _u16(data, off + 12), _u16(data, off + 14)
    out = []
    for i in range(named + ids):
        e = off + 16 + 8 * i
        if e + 8 > len(data):
            break
        out.append((_u32(data, e), _u32(data, e + 4)))
    return out


def _version_blob(data: bytes, base_rva: int) -> Optional[bytes]:
    """The RT_VERSION resource's bytes, found by walking type -> name -> language."""
    for ident, ptr in _dir_entries(data, 0):
        if ident & 0x80000000 or ident != RT_VERSION or not ptr & 0x80000000:
            continue
        for _name, ptr2 in _dir_entries(data, ptr & 0x7FFFFFFF):
            if not ptr2 & 0x80000000:
                continue
            for _lang, ptr3 in _dir_entries(data, ptr2 & 0x7FFFFFFF):
                if ptr3 & 0x80000000 or ptr3 + 16 > len(data):
                    continue
                rva, size = struct.unpack_from("<II", data, ptr3)
                start = rva - base_rva
                if 0 <= start and start + size <= len(data):
                    return data[start:start + size]
    return None


def _fixed_info(blob: bytes) -> Optional[Tuple[str, str]]:
    i = blob.find(_SIG_BYTES)
    while i >= 0:
        if i % 4 == 0 and i + 52 <= len(blob):
            fms, fls, pms, pls = struct.unpack_from("<IIII", blob, i + 8)
            return _fmt(fms, fls), _fmt(pms, pls)
        i = blob.find(_SIG_BYTES, i + 1)
    return None


def _fmt(ms: int, ls: int) -> str:
    return "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


def versions(path: str) -> Optional[Tuple[str, str]]:
    """(file version, product version) of a PE file, or None when it has no version resource."""
    try:
        with open(path, "rb") as f:
            h = _headers(f)
            if h is None:
                return None
            rsrc_rva, _rsrc_size, sections = h
            if not rsrc_rva:
                return None
            sec = next((s for s in sections if s.contains(rsrc_rva)), None)
            if sec is None or sec.raw_size == 0:
                return None
            f.seek(sec.raw_ptr)
            data = f.read(min(sec.raw_size, _MAX_RSRC))
    except OSError:
        return None
    rel = rsrc_rva - sec.vaddr
    blob = _version_blob(data[rel:], rsrc_rva)
    if blob is not None:
        found = _fixed_info(blob)
        if found:
            return found
    # a resource tree this walk does not follow: the VS_VERSION_INFO key, then its fixed part
    k = data.find(_KEY)
    if k >= 0:
        return _fixed_info(data[max(0, k - 6):k + 256])
    return None


def file_version(path: str) -> Optional[str]:
    v = versions(path)
    return v[0] if v else None


def parse_version(v: Optional[str]) -> Optional[Tuple[int, ...]]:
    if not v:
        return None
    try:
        return tuple(int(p) for p in v.split("."))
    except ValueError:
        return None


def older_than(v: Optional[str], ref: str) -> Optional[bool]:
    """True when version v is older than ref; None when v is unknown."""
    a, b = parse_version(v), parse_version(ref)
    if a is None or b is None:
        return None
    return a < b
