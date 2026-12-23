"""Only the pure parsing bits — the rest needs the OS it targets."""

from __future__ import annotations

import os

import pytest

from lapbot import platforms
from lapbot.platforms import UnsupportedPlatform, detect, linux
from lapbot.platforms.darwin import DarwinPlatform
from lapbot.platforms.linux import LinuxPlatform, _focused_pid, _LogindIdle


def test_detect_refuses_platforms_it_does_not_know(monkeypatch):
    monkeypatch.setattr("sys.platform", "aix7")
    with pytest.raises(UnsupportedPlatform, match="aix7"):
        detect()


def test_sway_tree_walk_finds_the_focused_window():
    tree = {
        "focused": False,
        "nodes": [
            {"focused": False, "pid": 100, "nodes": []},
            {"focused": False, "nodes": [{"focused": True, "pid": 4242, "nodes": []}]},
        ],
        "floating_nodes": [],
    }
    assert _focused_pid(tree) == 4242


def test_sway_tree_walk_copes_with_nothing_focused():
    assert _focused_pid({"focused": False, "nodes": [], "floating_nodes": []}) is None


def test_sway_tree_walk_checks_floating_windows_too():
    tree = {
        "focused": False,
        "nodes": [],
        "floating_nodes": [{"focused": True, "pid": 77}],
    }
    assert _focused_pid(tree) == 77


def test_logind_reports_zero_while_the_session_is_active():
    assert _LogindIdle.parse("IdleHint=no\nIdleSinceHint=0\n", now=1_786_000.0) == 0.0


def test_logind_converts_microseconds_since_the_epoch():
    # IdleSinceHint is microseconds, and it is easy to be six orders of
    # magnitude wrong here.
    out = "IdleHint=yes\nIdleSinceHint=1786000000000\n"
    assert _LogindIdle.parse(out, now=1_786_060.0) == pytest.approx(60.0)


def test_macos_idle_is_nanoseconds():
    assert DarwinPlatform.parse_idle(
        '  | |   "HIDIdleTime" = 12300000000\n'
    ) == pytest.approx(12.3)


def test_macos_idle_missing_field_is_unknown():
    assert DarwinPlatform.parse_idle("nothing useful here") is None


def test_a_practice_platform_cannot_power_off(monkeypatch):
    calls = []

    class Real(platforms.Platform):
        def shutdown(self):
            calls.append("off")

    monkeypatch.setattr(platforms, "_pick", Real)
    detect(practice=True).shutdown()
    assert calls == []


def test_linux_hears_about_a_desktop_that_came_up_later(monkeypatch):
    """At login the service is there first, and picks the coarse backend."""
    for name in linux.SESSION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    # What monkeypatch did not see being set, it would not take back.
    monkeypatch.setattr(os, "environ", dict(os.environ))
    built = []
    monkeypatch.setattr(
        linux, "_build_idle_backend", lambda: built.append(1) or f"backend {len(built)}"
    )
    said = "PATH=/usr/bin\nHOME=/home/mira\n"
    monkeypatch.setattr(linux, "run", lambda *_args, **_more: said)

    laptop = LinuxPlatform()
    laptop.refresh()
    assert len(built) == 1

    said += "WAYLAND_DISPLAY=wayland-0\nXDG_CURRENT_DESKTOP=sway\nLD_PRELOAD=evil.so\n"
    laptop.refresh()
    laptop.refresh()
    assert len(built) == 2
    assert os.environ["WAYLAND_DISPLAY"] == "wayland-0"
    assert "LD_PRELOAD" not in os.environ
