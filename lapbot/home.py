"""The one folder lapbot keeps on this machine: ~/.lapbot

    settings.env   the bot's token, and the account it obeys
    lapbot.lock    held by the running copy, so there is never a second one
    lapbot.log     what the background copy has to say

It is not in %APPDATA% on Windows, because Python from the Microsoft Store is
shown a private copy of that folder which nobody else can find.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

SETTINGS_NAME = "settings.env"
DRAFT_NAME = "settings.new"
LOCK_NAME = "lapbot.lock"
LOG_NAME = "lapbot.log"

SETTINGS_HEADER = (
    "# Written by `lapbot setup`. Keep it to yourself: whoever has the token\n"
    "# controls the bot. Every other setting is listed in .env.example."
)

# Windows hides a locked byte from every other program. The number at the start
# of the file has to stay readable, so the lock sits well behind it.
LOCK_POSITION = 4096

# Somebody else may hold our files for a moment: a program that looks whether we
# are running, or Windows, which is slow to let go of what was just deleted.
ATTEMPTS = 10
PAUSE = 0.1


def folder() -> Path:
    return Path(os.environ.get("LAPBOT_HOME") or Path.home() / ".lapbot")


def settings_file() -> Path:
    return folder() / SETTINGS_NAME


def log_file() -> Path:
    return folder() / LOG_NAME


def make_folder() -> None:
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)


def save_settings(values: dict[str, str]) -> None:
    """Change these settings and leave every other line as it was."""
    path = settings_file()
    lines = [SETTINGS_HEADER]
    if path.is_file():
        lines = path.read_text(encoding="utf-8").splitlines()
    left = dict(values)
    for number, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in left:
            lines[number] = f"{key}={left.pop(key)}"
    lines += [f"{key}={value}" for key, value in left.items()]

    # Written next to the old file and swapped in, so a crash halfway cannot
    # lose the token. It is private from the first byte, not made so later.
    make_folder()
    draft = folder() / DRAFT_NAME
    draft.unlink(missing_ok=True)
    handle = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(handle, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
    os.replace(draft, path)


def forget_everything() -> None:
    """Delete what lapbot saved, and nothing somebody else put there."""
    for name in (SETTINGS_NAME, DRAFT_NAME, LOCK_NAME, LOG_NAME, LOG_NAME + ".1"):
        (folder() / name).unlink(missing_ok=True)
    for _ in range(ATTEMPTS):
        try:
            folder().rmdir()
        except FileNotFoundError:
            return
        except OSError:  # still in use, or it holds something that is not ours
            time.sleep(PAUSE)


class Lock:
    """Held while the program lives. The system lets go of it however the
    program ends, so a crash can never leave a stale one behind."""

    def __init__(self) -> None:
        self._handle: int | None = None

    def grab(self) -> bool:
        """Take the lock without signing it. True when nobody else had it."""
        make_folder()
        path = folder() / LOCK_NAME
        handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(handle, LOCK_POSITION, os.SEEK_SET)
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(handle)
            return False
        self._handle = handle
        return True

    def take(self) -> bool:
        """Take the lock and leave our number in it, for `lapbot stop`."""
        for _ in range(ATTEMPTS):
            if self.grab():
                break
            time.sleep(PAUSE)
        else:
            return False
        os.ftruncate(self._handle, 0)
        os.lseek(self._handle, 0, os.SEEK_SET)
        os.write(self._handle, str(os.getpid()).encode())
        return True

    def release(self) -> None:
        if self._handle is not None:
            os.close(self._handle)
            self._handle = None


def running_pid() -> int | None:
    """The process number of the copy that is running, or None."""
    path = folder() / LOCK_NAME
    if not path.exists():
        return None
    lock = Lock()
    if lock.grab():
        lock.release()
        return None
    number = path.read_text(encoding="ascii", errors="ignore").strip()
    return int(number) if number.isdigit() else None
