"""Pick the right platform for whatever we're running on."""

from __future__ import annotations

import logging
import sys

from .base import Platform

log = logging.getLogger(__name__)


class UnsupportedPlatform(RuntimeError):
    pass


def detect(practice: bool = False) -> Platform:
    """The platform we are on. In a practice run it cannot power off."""
    platform = _pick()
    if practice:
        platform.shutdown = _pretend
    return platform


def _pretend() -> None:
    log.warning("practice run: this is where the laptop would power off")


def _pick() -> Platform:
    if sys.platform.startswith("linux"):
        from .linux import LinuxPlatform

        return LinuxPlatform()
    if sys.platform == "win32":
        from .windows import WindowsPlatform

        return WindowsPlatform()
    if sys.platform == "darwin":
        from .darwin import DarwinPlatform

        return DarwinPlatform()
    raise UnsupportedPlatform(
        f"no platform support for {sys.platform!r} — "
        "lapbot knows about linux, win32 and darwin."
    )


__all__ = ["Platform", "UnsupportedPlatform", "detect"]
