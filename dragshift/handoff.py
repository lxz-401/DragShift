"""Instant hand-off: if DragShift is already running, pass files to it and exit *before*
importing Qt. Right-click → DragShift / Send To then opens the menu in milliseconds."""
from __future__ import annotations

import json
import os
import sys
import urllib.parse


def ipc_name() -> str:
    return "DragShift-" + (os.environ.get("USERNAME") or os.environ.get("USER") or "user")


def parse_file_args(argv: list[str]) -> list[str]:
    """Parse positional file paths and file:// URIs from argv[1:], deduplicated and existing."""
    files: list[str] = []
    seen: set[str] = set()
    after_dashdash = False
    for arg in argv[1:]:
        if not after_dashdash:
            if arg == "--":
                after_dashdash = True
                continue
            if arg.startswith("-"):
                continue
        parsed = urllib.parse.urlparse(arg)
        if parsed.scheme == "file":
            p = urllib.parse.unquote(parsed.path)
            if parsed.netloc and parsed.netloc != "localhost":
                p = f"/{parsed.netloc}{p}"
            if sys.platform == "win32" and len(p) >= 3 and p[0] == "/" and p[2] == ":":
                p = p[1:]
        else:
            p = arg
        if os.path.exists(p):
            ap = os.path.abspath(p)
            if ap not in seen:
                seen.add(ap)
                files.append(ap)
    return files


def try_handoff(argv: list[str]) -> bool:
    if "--selftest" in argv:
        return False
    files = parse_file_args(argv)
    payload = {"files": files} if files else {"show": "--quiet" not in argv}
    data = json.dumps(payload).encode("utf-8")
    try:
        if sys.platform == "win32":
            path = "\\\\.\\pipe\\" + ipc_name()       # QLocalServer's named pipe: \\.\pipe\<name>
            with open(path, "wb", buffering=0) as f:
                f.write(data)
                import time
                time.sleep(0.15)  # let the running copy read before the pipe closes
            return True
        import socket
        import tempfile
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(os.path.join(tempfile.gettempdir(), ipc_name()))
        s.sendall(data)
        s.close()
        return True
    except OSError:
        return False
