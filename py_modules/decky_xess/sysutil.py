"""Small helpers: subprocesses with the system's libraries, atomic writes, checksums."""

import fcntl
import functools
import hashlib
import os
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple, Union


_held = threading.local()


@contextmanager
def state_lock(paths):
    """One writer across Decky's worker threads and the installed CLI. Load state inside the lock.
    Reentrant per thread: flock on a second open of the file would wait for this thread itself."""
    path = os.path.join(paths.base, ".lock")
    depth = getattr(_held, "depth", None)
    if depth is None:
        depth = _held.depth = {}
    if depth.get(path):
        depth[path] += 1
        try:
            yield
        finally:
            depth[path] -= 1
        return
    os.makedirs(paths.base, exist_ok=True)
    with open(path, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        depth[path] = 1
        try:
            yield
        finally:
            depth[path] = 0


def locked(fn):
    @functools.wraps(fn)
    def call(ctx, *args, **kwargs):
        with state_lock(ctx.paths):
            return fn(ctx, *args, **kwargs)
    return call


def clean_env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The environment for a system program: Decky's bundled Python sets LD_LIBRARY_PATH to its own libraries,
    which break programs like curl or bash; the value from before it (when it kept one) comes back."""
    env = dict(os.environ)
    for var in ("LD_LIBRARY_PATH", "LD_PRELOAD"):
        orig = env.pop(var + "_ORIG", None)
        env.pop(var, None)
        if orig:
            env[var] = orig
    if extra:
        env.update(extra)
    return env


def run(cmd: List[str], timeout: float = 60, cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
    """(exit status, stdout and stderr); 124 on a timeout, 127 when the program is missing."""
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env if env is not None else clean_env(), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        out = e.output or b""
        return 124, out.decode("utf-8", "replace") + "\n(timed out after %ss)" % timeout
    except OSError as e:
        return 127, str(e)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def atomic_write(path: str, data: Union[bytes, str], mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_if_changed(path: str, data: Union[bytes, str], mode: int = 0o644, *, check_mode=False) -> bool:
    """Keep the installed file (and its timestamps) if it already matches."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        with open(path, "rb") as f:
            if (not check_mode or os.fstat(f.fileno()).st_mode & 0o777 == mode) and f.read() == data:
                return False
    except FileNotFoundError:
        pass
    atomic_write(path, data, mode)
    return True


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_contains(path: str, needle: bytes, limit: int = 64 * 1024 * 1024) -> bool:
    """grep -a for one byte string, read in chunks."""
    try:
        with open(path, "rb") as f:
            tail = b""
            read = 0
            while read < limit:
                chunk = f.read(1 << 20)
                if not chunk:
                    return False
                read += len(chunk)
                if needle in tail + chunk:
                    return True
                tail = chunk[-(len(needle) - 1):] if len(needle) > 1 else b""
    except OSError:
        return False
    return False


def mtime(path: str) -> Optional[float]:
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None
