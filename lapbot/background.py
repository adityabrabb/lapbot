"""Keep lapbot running: now, and again after every login.

Each system has its own place for that. None of them needs an administrator.

    Windows   the Run key in the registry
    macOS     a LaunchAgent
    Linux     a systemd user service
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil

from . import home

RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
MAC_PREFIX = "com.github.adityabrabb."

# For Windows and macOS. On Linux the journal keeps the log.
LOG_TO_FILE = "--background"

# How we are started: as `lapbot`, with `-m lapbot`, or with agent.py.
OUR_NAMES = {"lapbot", "agent"}

COMMAND_TIMEOUT = 30.0
START_TIMEOUT = 20.0
STOP_TIMEOUT = 10.0
LOOK_AGAIN = 0.2

# How often we ask macOS whether the old copy is gone, once a second.
MAC_ATTEMPTS = 10

UNIT = """\
[Unit]
Description=lapbot, answers Telegram for this laptop

[Service]
ExecStart={command}
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=10
# 2 is a mistake in the settings. Trying again does not repair those.
RestartPreventExitStatus=2

[Install]
WantedBy=default.target
"""


class BackgroundError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# what the rest of lapbot uses
# --------------------------------------------------------------------------
def start() -> None:
    """Run in the background from now on, also after a restart."""
    stop()
    home.make_folder()
    system = _system()
    started = time.time()
    try:
        system.enable([_python(), "-m", "lapbot", *_own_folder()])
        _wait_until_it_runs(started)
    except BackgroundError:
        system.disable()
        raise


def stop() -> bool:
    """Stop the running copy and take it out of the login. Returns whether
    there was one."""
    was_running = home.running_pid() is not None
    _system().disable()
    pid = home.running_pid()
    if pid is not None:
        _end(pid)
        if home.running_pid() is not None:
            raise BackgroundError(f"lapbot does not stop. It is process {pid}.")
    return was_running


def is_on() -> bool:
    """Whether it starts at login."""
    return _system().is_enabled()


def _wait_until_it_runs(started: float) -> None:
    """"The system took the order" does not mean that it runs."""
    give_up = time.monotonic() + START_TIMEOUT
    while home.running_pid() is None:
        if time.monotonic() > give_up:
            reason = _end_of_log(started) or "Run `lapbot` to see why."
            raise BackgroundError(f"it did not start. {reason}")
        time.sleep(LOOK_AGAIN)


# --------------------------------------------------------------------------
# one class per system
# --------------------------------------------------------------------------
class _Windows:
    def __init__(self) -> None:
        self._child: subprocess.Popen | None = None

    def enable(self, command: list[str]) -> None:
        command = [*command, LOG_TO_FILE]
        # Through reg.exe: Python from the Microsoft Store may be writing to a
        # private copy of the registry, which Windows never reads at login.
        line = subprocess.list2cmdline(command)
        _run(["reg", "add", RUN_KEY, "/v", _name(), "/d", line, "/f"])
        self._child = subprocess.Popen(
            command,
            cwd=home.folder(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    def disable(self) -> None:
        _run(["reg", "delete", RUN_KEY, "/v", _name(), "/f"], check=False)
        if self._child is not None:
            self._child.kill()

    def is_enabled(self) -> bool:
        return _run(["reg", "query", RUN_KEY, "/v", _name()], check=False)


class _Mac:
    def __init__(self) -> None:
        self._label = MAC_PREFIX + _name()
        self._plist = Path.home() / "Library/LaunchAgents" / f"{self._label}.plist"
        self._domain = f"gui/{os.getuid()}"

    def enable(self, command: list[str]) -> None:
        self._plist.parent.mkdir(parents=True, exist_ok=True)
        self._plist.write_bytes(
            plistlib.dumps(
                {
                    "Label": self._label,
                    "ProgramArguments": [*command, LOG_TO_FILE],
                    "WorkingDirectory": str(home.folder()),
                    "RunAtLoad": True,
                    # Bring it back after a crash, not after a normal end.
                    "KeepAlive": {"SuccessfulExit": False},
                }
            )
        )
        _run(["launchctl", "bootstrap", self._domain, str(self._plist)])

    def disable(self) -> None:
        job = f"{self._domain}/{self._label}"
        _run(["launchctl", "bootout", job], check=False)
        # That may return before the job is gone. Until then launchd would bring
        # it back, and refuse a new one.
        for _ in range(MAC_ATTEMPTS):
            if not _run(["launchctl", "print", job], check=False):
                break
            time.sleep(1)
        else:
            raise BackgroundError("macOS does not let go of it. Log out and in again.")
        self._plist.unlink(missing_ok=True)

    def is_enabled(self) -> bool:
        return self._plist.is_file()


class _Systemd:
    def __init__(self) -> None:
        config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        self._unit = Path(config) / "systemd/user" / f"{_name()}.service"

    def enable(self, command: list[str]) -> None:
        if shutil.which("systemctl") is None:
            raise BackgroundError(
                "this Linux has no systemd. Add this to your startup programs: "
                + " ".join(command)
            )
        self._unit.parent.mkdir(parents=True, exist_ok=True)
        text = UNIT.format(command=" ".join(_quote(part) for part in command))
        self._unit.write_text(text, encoding="utf-8")
        _run(["systemctl", "--user", "daemon-reload"])
        _run(["systemctl", "--user", "enable", self._unit.name])
        _run(["systemctl", "--user", "restart", self._unit.name])

    def disable(self) -> None:
        if not self._unit.is_file():
            return
        _run(["systemctl", "--user", "disable", "--now", self._unit.name], check=False)
        self._unit.unlink(missing_ok=True)
        _run(["systemctl", "--user", "daemon-reload"], check=False)

    def is_enabled(self) -> bool:
        return self._unit.is_file()


def _system() -> _Windows | _Mac | _Systemd:
    if sys.platform == "win32":
        return _Windows()
    if sys.platform == "darwin":
        return _Mac()
    return _Systemd()


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _python() -> str:
    """The Python we run on. On Windows, its twin that opens no window."""
    if os.name == "nt":
        quiet = Path(sys.executable).with_name("pythonw.exe")
        if quiet.exists():
            return str(quiet)
    return sys.executable


def _end_of_log(since: float) -> str:
    """The last line of the log, unless it is about some earlier day."""
    try:
        if home.log_file().stat().st_mtime < since:
            return ""
        lines = home.log_file().read_text(encoding="utf-8").splitlines()
    except OSError:  # never written, like on Linux, where the journal has it
        return ""
    return lines[-1] if lines else ""


def _own_folder() -> list[str]:
    """What starts at login has to be told about a folder chosen by hand."""
    if not os.environ.get("LAPBOT_HOME"):
        return []
    return ["--home", str(home.folder().resolve())]


def _name() -> str:
    """The name of our entry. A copy with a folder of its own has an entry of
    its own, so two of them never switch each other off."""
    if not os.environ.get("LAPBOT_HOME"):
        return "lapbot"
    chosen = os.path.normcase(home.folder().resolve())
    return "lapbot-" + hashlib.sha256(chosen.encode()).hexdigest()[:8]


def _quote(part: str) -> str:
    """For a unit file, where % and $ have a meaning of their own."""
    escaped = part.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped.replace("%", "%%").replace("$", "$$") + '"'


def _run(command: list[str], check: bool = True) -> bool:
    """Run a system command and say whether it worked."""
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        if check:
            raise BackgroundError(f"{command[0]}: {exc}") from exc
        return False
    if check and done.returncode:
        said = (done.stderr or done.stdout).strip()
        raise BackgroundError(f"{' '.join(command[:3])}: {said}")
    return done.returncode == 0


def _end(pid: int) -> None:
    try:
        process = psutil.Process(pid)
        # The number comes from a file. Never end somebody else's program.
        if not OUR_NAMES & {Path(part).stem for part in process.cmdline()[1:]}:
            return
        process.terminate()
        try:
            process.wait(STOP_TIMEOUT)
        except psutil.TimeoutExpired:
            process.kill()
            process.wait(STOP_TIMEOUT)
    except (psutil.NoSuchProcess, psutil.AccessDenied):  # gone, or not ours
        return
