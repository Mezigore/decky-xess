"""The Intel GPU's PCI device ID from sysfs."""

import os
import re
from typing import Dict, List, Optional

SYS_DRM = "/sys/class/drm"


def _hex(path: str) -> Optional[int]:
    try:
        with open(path) as f:
            return int(f.read().strip(), 16)
    except (OSError, ValueError):
        return None


def gpus(sys_drm: str = SYS_DRM) -> List[Dict]:
    out = []
    try:
        names = sorted(os.listdir(sys_drm))
    except OSError:
        return out
    for name in names:
        if not re.fullmatch(r"card\d+", name):
            continue
        dev = os.path.join(sys_drm, name, "device")
        vendor, device = _hex(os.path.join(dev, "vendor")), _hex(os.path.join(dev, "device"))
        if vendor is not None and device is not None:
            out.append({"card": name, "vendor": vendor, "device": device})
    return out


def intel_gpu(sys_drm: str = SYS_DRM) -> Optional[Dict]:
    return next((g for g in gpus(sys_drm) if g["vendor"] == 0x8086), None)
