"""Linux integration (X11 — XFCE, MATE, Cinnamon, KDE/GNOME on Xorg).

* Trigger: XQueryPointer gives the global button + modifier state; XQueryKeymap gives Escape.
  No extra packages or permissions needed (plain libX11 via ctypes).
* Compositing: XFCE often runs without a compositor (xfwm4 compositing off, or slow GPUs).
  Then translucent windows would show black corners, so callers shape windows with masks.
* Wayland sessions don't expose global input state, so the Shift trigger is unavailable
  there; right-click → Open With DragShift still works.
* Start at login: ~/.config/autostart/dragshift.desktop
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

BUTTON1, SHIFT, CONTROL, MOD1 = 1 << 8, 1 << 0, 1 << 2, 1 << 3
KEY_MASKS = {"shift": SHIFT, "ctrl": CONTROL, "alt": MOD1}


class _X11:
    def __init__(self):
        self.ok = False
        if os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
            return
        path = ctypes.util.find_library("X11")
        if not path or not os.environ.get("DISPLAY"):
            return
        try:
            x = ctypes.cdll.LoadLibrary(path)
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
            x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x.XKeysymToKeycode.restype = ctypes.c_ubyte
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XInternAtom.restype = ctypes.c_ulong
            x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x.XGetSelectionOwner.restype = ctypes.c_ulong
            x.XDefaultScreen.argtypes = [ctypes.c_void_p]
            self.x = x
            self.dpy = x.XOpenDisplay(None)       # our own connection: thread-safe vs Qt's
            if not self.dpy:
                return
            self.root = x.XDefaultRootWindow(self.dpy)
            self.esc = x.XKeysymToKeycode(self.dpy, 0xFF1B)
            self.ok = True
        except Exception:
            self.ok = False

    def mask(self) -> int:
        w = ctypes.c_ulong()
        i = ctypes.c_int()
        m = ctypes.c_uint()
        self.x.XQueryPointer(self.dpy, self.root, ctypes.byref(w), ctypes.byref(w), ctypes.byref(i),
                             ctypes.byref(i), ctypes.byref(i), ctypes.byref(i), ctypes.byref(m))
        return m.value

    def escape(self) -> bool:
        keys = ctypes.create_string_buffer(32)
        self.x.XQueryKeymap(self.dpy, keys)
        return bool(keys.raw[self.esc // 8] & (1 << (self.esc % 8)))

    def composited(self) -> bool:
        scr = self.x.XDefaultScreen(self.dpy)
        atom = self.x.XInternAtom(self.dpy, f"_NET_WM_CM_S{scr}".encode(), 0)
        return bool(self.x.XGetSelectionOwner(self.dpy, atom))


_X = None


def x11() -> _X11:
    global _X
    if _X is None:
        _X = _X11()
    return _X


def is_wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or (
        bool(os.environ.get("WAYLAND_DISPLAY")) and not os.environ.get("DISPLAY"))


def available() -> bool:
    if is_wayland():
        return False
    return x11().ok


# ---------------------------------------------------------------- input state
def left_button_down() -> bool:
    x = x11()
    return bool(x.mask() & BUTTON1) if x.ok else False


def key_down(name: str) -> bool:
    x = x11()
    return bool(x.mask() & KEY_MASKS.get(name, SHIFT)) if x.ok else False


def escape_down() -> bool:
    x = x11()
    return x.escape() if x.ok else False


# ---------------------------------------------------------------- compositing
def composited() -> bool:
    """True if a compositing manager runs (translucent windows work)."""
    if os.environ.get("DRAGSHIFT_FORCE_NO_COMPOSITOR"):
        return False
    if is_wayland():
        return True
    x = x11()
    return x.composited() if x.ok else True


# ---------------------------------------------------------------- wallpaper (Wayland backdrop)
_WALLPAPER_CACHE: tuple[tuple[Path, int, int, int], object] | None = None


def _gsettings_get(schema: str, key: str) -> str:
    if not shutil.which("gsettings"):
        return ""
    try:
        r = subprocess.run(["gsettings", "get", schema, key],
                           capture_output=True, text=True, timeout=2)
        if r.returncode == 0:
            return r.stdout.strip().strip("'\"")
    except Exception:
        pass
    return ""


def _decode_wallpaper_uri(val: str) -> Path | None:
    val = val.strip().strip("'\"")
    if not val:
        return None
    if val.startswith("file://"):
        parsed = urllib.parse.urlparse(val)
        if parsed.scheme != "file":
            return None
        raw_path = urllib.parse.unquote(parsed.path)
        if parsed.netloc and parsed.netloc != "localhost":
            raw_path = f"/{parsed.netloc}{raw_path}"
        p = Path(raw_path)
    else:
        p = Path(val).expanduser()
    try:
        return p if p.is_file() else None
    except OSError:
        return None


def wallpaper_path() -> Path | None:
    """Current desktop wallpaper path on GNOME/Linux, or None if unavailable."""
    scheme = _gsettings_get("org.gnome.desktop.interface", "color-scheme")
    keys = ("picture-uri-dark", "picture-uri") if scheme == "prefer-dark" else ("picture-uri", "picture-uri-dark")
    for key in keys:
        p = _decode_wallpaper_uri(_gsettings_get("org.gnome.desktop.background", key))
        if p is not None:
            return p
    fallback = Path.home() / ".config" / "background"
    try:
        if fallback.is_file():
            return fallback
    except OSError:
        pass
    return None


def wallpaper_backdrop(x: int, y: int, w: int, h: int, screen_w: int = 0, screen_h: int = 0):
    """Cropped RGB PIL image from the desktop wallpaper for liquid-glass on Wayland."""
    global _WALLPAPER_CACHE
    if w <= 0 or h <= 0:
        return None
    path = wallpaper_path()
    if path is None:
        return None
    try:
        from PIL import Image, ImageOps
        mtime = path.stat().st_mtime_ns
        sw = max(screen_w if screen_w > 0 else 1920, w)
        sh = max(screen_h if screen_h > 0 else 1080, h)
        key = (path, mtime, sw, sh)
        if _WALLPAPER_CACHE is not None and _WALLPAPER_CACHE[0] == key:
            bg = _WALLPAPER_CACHE[1]
        else:
            with Image.open(path) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
            bg = ImageOps.fit(im, (sw, sh), method=Image.LANCZOS)
            _WALLPAPER_CACHE = (key, bg)
        if (x == 0 and y == 0) or x < 0 or y < 0:
            cx = max(0, (sw - w) // 2)
            cy = max(0, (sh - h) // 2)
        else:
            cx = max(0, min(x, sw - w))
            cy = max(0, min(y, sh - h))
        return bg.crop((cx, cy, cx + w, cy + h))
    except Exception:
        return None


# ---------------------------------------------------------------- file manager
def reveal(path: str) -> bool:
    """Select the file in the file manager (Nautilus, Thunar, Dolphin… via FileManager1)."""
    uri = Path(path).resolve().as_uri()
    escaped_uri = uri.replace("\\", "\\\\").replace('"', '\\"')
    parent = str(Path(path).parent)
    cmds = (
        (["gdbus", "call", "--session",
          "--dest", "org.freedesktop.FileManager1",
          "--object-path", "/org/freedesktop/FileManager1",
          "--method", "org.freedesktop.FileManager1.ShowItems",
          f'["{escaped_uri}"]', '""'], 5),
        (["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
          "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
          f"array:string:{uri}", "string:"], 3),
        (["thunar", parent], 3),
        (["xdg-open", parent], 3),
    )
    for cmd, timeout in cmds:
        if shutil.which(cmd[0]):
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=timeout)
                if r.returncode == 0:
                    return True
            except Exception:
                continue
    return False


# ---------------------------------------------------------------- start at login
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "dragshift.desktop"


def _exec() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --quiet'
    return f'"{sys.executable}" -m dragshift --quiet'


def autostart_enabled() -> bool:
    return AUTOSTART.exists()


def set_autostart(on: bool):
    if on:
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Name=DragShift",
            f"Exec={_exec()}",
        ]
        if not getattr(sys, "frozen", False):
            repo_root = Path(__file__).resolve().parent.parent
            lines.append(f"Path={repo_root}")
        lines += [
            "Icon=dragshift",
            "StartupWMClass=dragshift",
            "X-GNOME-Autostart-enabled=true",
            "Comment=Shift+drag file converter",
        ]
        AUTOSTART.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif AUTOSTART.exists():
        AUTOSTART.unlink()
