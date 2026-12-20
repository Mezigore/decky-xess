#!/usr/bin/env python3
"""Development helper (not part of the plugin): evaluates a JavaScript expression in Steam's SharedJSContext
through Steam's CEF remote debugging (127.0.0.1:8080, which Decky Loader turns on) and prints the result as JSON.
The plugin's frontend runs in that context, so this reaches the same Steam API it uses, e.g.

  steam-js.py 'appDetailsStore.GetAppDetails(1182900).strLaunchOptions'
  steam-js.py 'SteamClient.Apps.SetAppLaunchOptions(1182900, "%command%")'

Python 3 standard library only (a minimal WebSocket client)."""

import base64
import json
import os
import socket
import struct
import sys
import urllib.request
from urllib.parse import urlparse


def _connect(url: str) -> socket.socket:
    u = urlparse(url)
    s = socket.create_connection((u.hostname, u.port or 80), timeout=float(os.environ.get("STEAM_JS_TIMEOUT", "60")))
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
               % (u.path, u.hostname, u.port or 80, key)).encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = s.recv(4096)
        if not chunk:
            raise RuntimeError("connection closed during the handshake")
        head += chunk
    if b" 101 " not in head.split(b"\r\n", 1)[0]:
        raise RuntimeError("handshake refused: %r" % head[:80])
    return s


def _send(s: socket.socket, text: str) -> None:
    data = text.encode()
    n = len(data)
    if n < 126:
        hdr = struct.pack("!BB", 0x81, 0x80 | n)
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x81, 0x80 | 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
    mask = os.urandom(4)
    s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def _exact(s: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise RuntimeError("connection closed")
        buf += chunk
    return buf


def _recv(s: socket.socket) -> str:
    parts = []
    while True:
        b1, b2 = _exact(s, 2)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", _exact(s, 2))[0]
        elif n == 127:
            n = struct.unpack("!Q", _exact(s, 8))[0]
        payload = _exact(s, n)
        if b1 & 0x0F == 0x8:
            raise RuntimeError("closed by Steam")
        parts.append(payload)
        if b1 & 0x80:
            return b"".join(parts).decode("utf-8", "replace")


def evaluate(expr: str, target: str = "SharedJSContext", port: int = 8080):
    with urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=10) as r:
        tabs = json.load(r)
    target = os.environ.get("STEAM_JS_TARGET", target)
    tab = next(t for t in tabs if t.get("title") == target)
    s = _connect(tab["webSocketDebuggerUrl"])
    try:
        _send(s, json.dumps({"id": 1, "method": "Runtime.evaluate",
                             "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
        while True:
            msg = json.loads(_recv(s))
            if msg.get("id") == 1:
                return msg
    finally:
        s.close()


if __name__ == "__main__":
    res = evaluate(sys.argv[1])
    r = res.get("result", {})
    if "exceptionDetails" in r:
        print(json.dumps(r["exceptionDetails"], indent=2))
        sys.exit(1)
    print(json.dumps(r.get("result", {}).get("value")))
