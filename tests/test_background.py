"""What we ask of each system, without asking it."""

from __future__ import annotations

import plistlib
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lapbot import background


@pytest.fixture
def orders(monkeypatch, tmp_path) -> list[list[str]]:
    """The commands that would have been run. All of them succeed."""
    given: list[list[str]] = []
    monkeypatch.setattr(
        background, "_run", lambda command, check=True: given.append(command) or True
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("os.getuid", lambda: 501, raising=False)
    return given


def test_the_systemd_unit(orders, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/systemctl")
    monkeypatch.delenv("LAPBOT_HOME")
    system = background._Systemd()
    system.enable(["/home/mira/100% $new \"x\"/python", "-m", "lapbot"])
    unit = tmp_path / "systemd/user/lapbot.service"
    start = next(
        line
        for line in unit.read_text(encoding="utf-8").splitlines()
        if line.startswith("ExecStart=")
    )
    assert start == (
        'ExecStart="/home/mira/100%% $$new \\"x\\"/python" "-m" "lapbot"'
    )
    assert ["systemctl", "--user", "restart", "lapbot.service"] in orders
    system.disable()
    assert not unit.exists()


def test_linux_without_systemd_says_what_to_do(orders, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(background.BackgroundError, match="python -m lapbot"):
        background._Systemd().enable(["python", "-m", "lapbot"])


def test_the_mac_agent(orders, monkeypatch, tmp_path):
    monkeypatch.delenv("LAPBOT_HOME")
    system = background._Mac()
    system.enable(["/usr/bin/python3", "-m", "lapbot"])
    plist = tmp_path / "Library/LaunchAgents/com.github.adityabrabb.lapbot.plist"
    agent = plistlib.loads(plist.read_bytes())
    assert agent["ProgramArguments"][1:] == ["-m", "lapbot", "--background"]
    assert agent["RunAtLoad"]
    assert orders == [["launchctl", "bootstrap", "gui/501", str(plist)]]


@pytest.mark.parametrize(("looks", "gone"), [(3, True), (99, False)])
def test_a_mac_has_let_go_before_we_go_on(orders, monkeypatch, looks, gone):
    """While the job is still there, macOS would start it again."""
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    system = background._Mac()
    system.enable(["python"])
    asked = []

    def still_there(command, check=True):
        asked.append(command[1])
        return asked.count("print") < looks

    monkeypatch.setattr(background, "_run", still_there)
    if gone:
        system.disable()
        assert asked == ["bootout", "print", "print", "print"]
    else:
        with pytest.raises(background.BackgroundError, match="does not let go"):
            system.disable()
    assert system.is_enabled() is not gone


def test_a_failed_start_leaves_nothing_at_login(monkeypatch):
    class Broken:
        on = False

        def enable(self, _command):
            self.on = True
            raise background.BackgroundError("no")

        def disable(self):
            self.on = False

    system = Broken()
    monkeypatch.setattr(background, "_system", lambda: system)
    with pytest.raises(background.BackgroundError):
        background.start()
    assert not system.on


def test_a_copy_with_its_own_folder_has_its_own_entry(monkeypatch, tmp_path):
    names = set()
    for folder in ("one", "two"):
        monkeypatch.setenv("LAPBOT_HOME", str(tmp_path / folder))
        names.add(background._name())
        assert background._own_folder() == ["--home", str((tmp_path / folder).resolve())]
    monkeypatch.delenv("LAPBOT_HOME")
    names.add(background._name())
    assert len(names) == 3
    assert background._own_folder() == []


def test_it_never_ends_somebody_elses_program():
    """The number in the lock file could belong to anything by now."""
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        background._end(other.pid)
        time.sleep(0.3)
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()
