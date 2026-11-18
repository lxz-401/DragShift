"""Unit tests for Linux / GNOME Wayland adaptations."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from dragshift import convert, handoff

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux-only tests")


def test_parse_file_args_plain_uri_dedup_and_dashdash(tmp_path: Path):
    f1 = tmp_path / "photo 1, test.png"
    f2 = tmp_path / "-leading-dash.jpg"
    f1.write_bytes(b"a")
    f2.write_bytes(b"b")
    missing = tmp_path / "nope.png"

    argv = [
        "dragshift",
        "--quiet",
        str(f1),
        f1.resolve().as_uri(),       # duplicate via file:// URI (with space & comma)
        str(missing),
        "--",
        str(f2),
    ]
    out = handoff.parse_file_args(argv)
    assert out == [str(f1.resolve()), str(f2.resolve())]


def test_wayland_available_returns_false(monkeypatch):
    from dragshift import platform_linux

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("DISPLAY", ":0")  # XWayland present
    assert platform_linux.is_wayland() is True
    assert platform_linux.available() is False
    assert platform_linux.composited() is True


def test_wallpaper_backdrop_crops_and_caches(tmp_path: Path, monkeypatch):
    from dragshift import platform_linux

    wp = tmp_path / "bg.jpg"
    Image.new("RGB", (640, 360), (40, 120, 210)).save(wp)

    monkeypatch.setattr(platform_linux, "wallpaper_path", lambda: wp)
    monkeypatch.setattr(platform_linux, "_WALLPAPER_CACHE", None)

    im = platform_linux.wallpaper_backdrop(0, 0, 200, 150, 800, 600)
    assert im is not None
    assert im.size == (200, 150)
    assert im.mode == "RGB"

    # Second call hits cache with same dimensions
    im2 = platform_linux.wallpaper_backdrop(50, 60, 200, 150, 800, 600)
    assert im2 is not None
    assert im2.size == (200, 150)


def test_reveal_uses_gdbus_with_comma_in_filename(tmp_path: Path, monkeypatch):
    from dragshift import platform_linux

    f = tmp_path / "a, b's file.png"
    f.write_bytes(b"x")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return mock.Mock(returncode=0)

    monkeypatch.setattr(platform_linux.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "gdbus" else None)
    monkeypatch.setattr(platform_linux.subprocess, "run", fake_run)

    assert platform_linux.reveal(str(f)) is True
    assert len(calls) == 1
    assert calls[0][0] == "gdbus"
    assert "org.freedesktop.FileManager1.ShowItems" in calls[0]
    assert f.resolve().as_uri() in calls[0][-2]


def test_autostart_includes_path_and_wmclass(tmp_path: Path, monkeypatch):
    from dragshift import platform_linux

    auto = tmp_path / "autostart" / "dragshift.desktop"
    monkeypatch.setattr(platform_linux, "AUTOSTART", auto)
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    platform_linux.set_autostart(True)
    text = auto.read_text(encoding="utf-8")
    assert "StartupWMClass=dragshift" in text
    assert f"Path={Path(platform_linux.__file__).resolve().parent.parent}" in text
    assert platform_linux.autostart_enabled() is True

    platform_linux.set_autostart(False)
    assert platform_linux.autostart_enabled() is False


def test_avif_support_flag_matches_targets():
    targets = convert.targets_for("image", ".png")
    assert ("AVIF" in targets) == convert.AVIF_OK
