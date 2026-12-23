"""The whole program, as somebody would use it, against our own Telegram.

Every run here is a practice run. Nothing in this file may ever start lapbot
without LAPBOT_PRACTICE, because it would switch off the computer it runs on.
It is set twice: in the environment, and in the settings file for the copy that
the system starts, which does not get our environment.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

import pytest
from fake_telegram import OWNER, TOKEN, FakeTelegramServer

STRANGER = 666


@pytest.fixture
def telegram():
    server = FakeTelegramServer()
    yield server
    server.close()


class Laptop:
    """The program in a terminal, and somebody typing into it."""

    def __init__(self, home, telegram: FakeTelegramServer) -> None:
        settings = {
            "LAPBOT_PRACTICE": "1",
            "TELEGRAM_API_URL": telegram.url,
            "SHUTDOWN_GRACE_SECONDS": "2",
            "DEVICE_NAME": "miras-laptop",
        }
        home.mkdir(exist_ok=True)
        (home / "settings.env").write_text(
            "".join(f"{key}={value}\n" for key, value in settings.items()),
            encoding="utf-8",
        )
        self.env = {
            **os.environ,
            **settings,
            "LAPBOT_HOME": str(home),
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
        }
        self.screen = ""
        self._process: subprocess.Popen | None = None

    def run(self, *arguments: str) -> None:
        self.screen = ""
        self._process = subprocess.Popen(
            [sys.executable, "-m", "lapbot", *arguments],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
        )
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        while True:
            letter = self._process.stdout.read(1)
            if not letter:
                return
            self.screen += letter

    def type(self, text: str) -> None:
        self._process.stdin.write(text + "\n")
        self._process.stdin.flush()

    def see(self, pattern: str, within: float = 20) -> re.Match:
        give_up = time.monotonic() + within
        while time.monotonic() < give_up:
            found = re.search(pattern, self.screen)
            if found:
                return found
            time.sleep(0.05)
        raise AssertionError(f"never saw {pattern!r} in:\n{self.screen}")

    def ended(self, within: float = 20) -> int:
        return self._process.wait(within)

    def close(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.kill()
            self._process.wait()


@pytest.fixture
def laptop(own_folder, telegram):
    machine = Laptop(own_folder, telegram)
    yield machine
    machine.close()


def connect(laptop: Laptop, telegram: FakeTelegramServer) -> None:
    """The setup up to the last question."""
    laptop.see("Paste the token here")
    laptop.type(f"Use this token to access the HTTP API: {TOKEN}")
    code = laptop.see(r"\?start=([A-Z0-9]{8})").group(1)
    laptop.see("Waiting for your phone")
    telegram.type(f"/start {code}")
    telegram.read("Connected to miras-laptop")
    laptop.see("Start lapbot whenever you log in")


def test_from_nothing_to_a_shutdown(laptop, telegram, own_folder):
    laptop.run("setup")
    connect(laptop, telegram)
    laptop.type("n")
    laptop.see("works while this window is open")

    telegram.type("/status")
    assert "[miras-laptop]" in telegram.read("🟢")

    telegram.type("/shutdown", sender=STRANGER)
    assert telegram.heard_nothing(chat=STRANGER, during=0.5)

    telegram.type("/shutdown")
    telegram.read("Powering off in 2s")
    telegram.type("/cancel")
    telegram.read("Cancelled")

    telegram.type("/shutdown", age=3600)
    telegram.read("left the laptop on")

    telegram.type("/shutdown")
    telegram.read("Powering off in 2s")
    telegram.read("This is where I would power off")

    assert [c["command"] for c in telegram.commands] == ["status", "shutdown", "cancel"]
    assert TOKEN not in laptop.screen.replace(f"API: {TOKEN}", "")
    saved = (own_folder / "settings.env").read_text(encoding="utf-8")
    assert f"LAPBOT_TOKEN={TOKEN}" in saved
    assert f"LAPBOT_OWNER={OWNER}" in saved


def test_mistakes_during_the_setup(laptop, telegram):
    telegram.webhook = "https://n8n.example/webhook/1"
    laptop.run("setup")
    laptop.see("Paste the token here")
    laptop.type("what token")
    laptop.see("No token in there")
    laptop.type(TOKEN[:-1] + "x")
    laptop.see("does not know this token")
    laptop.type(TOKEN)
    laptop.see("already works for n8n.example")
    laptop.type("")
    laptop.see("send /newbot to BotFather for another one")
    assert telegram.webhook
    laptop.type(TOKEN)
    laptop.see("(?s)already works.*already works")
    laptop.type("y")
    code = laptop.see(r"\?start=([A-Z0-9]{8})").group(1)

    telegram.type("/start")
    telegram.read("Almost there")
    telegram.type("/start ABCDEFGH", sender=STRANGER)
    telegram.read("Almost there", chat=STRANGER)
    # Typed by hand works as well.
    telegram.type(code.lower())
    telegram.read("Connected to miras-laptop")
    laptop.see("Connected to Mira")
    assert not telegram.webhook


def test_only_one_copy_runs(laptop, telegram, own_folder):
    laptop.run("setup")
    connect(laptop, telegram)
    laptop.type("n")
    telegram.type("/status")
    telegram.read("🟢")

    saved = (own_folder / "settings.env").read_bytes()
    second = Laptop(own_folder, telegram)
    (own_folder / "settings.env").write_bytes(saved)
    second.run()
    second.see("already running")
    assert second.ended() == 0
    assert telegram.conflicts == 0


def test_without_a_setup_and_without_a_keyboard(laptop):
    laptop.run()
    laptop.see("not set up yet")
    assert laptop.ended() == 2


@pytest.mark.skipif(
    not os.environ.get("LAPBOT_TEST_BACKGROUND"),
    reason="adds a login entry and removes it again; set LAPBOT_TEST_BACKGROUND=1",
)
def test_in_the_background(laptop, telegram, own_folder):
    laptop.run("setup")
    connect(laptop, telegram)
    try:
        laptop.type("y")
        laptop.see("You can close this window", within=40)
        assert laptop.ended() == 0
        telegram.type("/status")
        telegram.read("🟢")

        laptop.run("start")
        laptop.see("will start at login")
        assert laptop.ended() == 0
        telegram.type("/status")
        telegram.read("🟢")
    finally:
        laptop.run("stop")
        laptop.see("will not start at login any more")
        assert laptop.ended() == 0
    telegram.type("/status")
    assert telegram.heard_nothing(chat=OWNER, during=2)

    laptop.run("stop")
    laptop.see("It was not running")
    assert laptop.ended() == 0
    laptop.run("uninstall")
    laptop.see("forgot the bot")
    assert laptop.ended() == 0
    assert not own_folder.exists()
