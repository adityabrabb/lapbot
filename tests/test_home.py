from __future__ import annotations

import os
import stat
import subprocess
import sys

import pytest

from lapbot import home
from lapbot.config import load_dotenv


def test_saving_changes_only_what_it_was_given(own_folder, monkeypatch):
    own_folder.mkdir()
    before = "# mine\nDEVICE_NAME=thinkpad\nLAPBOT_TOKEN=old\n"
    home.settings_file().write_text(before, encoding="utf-8")
    home.save_settings({"LAPBOT_TOKEN": "new", "LAPBOT_OWNER": "42"})
    assert home.settings_file().read_text(encoding="utf-8") == (
        "# mine\nDEVICE_NAME=thinkpad\nLAPBOT_TOKEN=new\nLAPBOT_OWNER=42\n"
    )
    monkeypatch.setattr(os, "environ", {"LAPBOT_HOME": str(own_folder)})
    load_dotenv(home.settings_file())
    assert os.environ["LAPBOT_TOKEN"] == "new"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_nobody_else_can_read_the_token():
    home.save_settings({"LAPBOT_TOKEN": "secret"})
    assert stat.S_IMODE(home.settings_file().stat().st_mode) == 0o600
    assert stat.S_IMODE(home.folder().stat().st_mode) == 0o700


def test_there_is_one_lock():
    first, second = home.Lock(), home.Lock()
    assert home.running_pid() is None
    assert first.take()
    assert home.running_pid() == os.getpid()
    assert not second.grab()
    first.release()
    assert home.running_pid() is None
    assert second.take()
    second.release()


def test_a_crash_leaves_no_lock_behind(own_folder):
    code = "import os; from lapbot import home; home.Lock().take(); os._exit(1)"
    subprocess.run([sys.executable, "-c", code], check=False)
    assert (own_folder / home.LOCK_NAME).exists()
    assert home.running_pid() is None


def test_forgetting_leaves_other_peoples_files_alone(own_folder):
    home.save_settings({"LAPBOT_TOKEN": "secret"})
    # Left behind by a crash halfway, and with the token in it.
    (own_folder / home.DRAFT_NAME).write_text("LAPBOT_TOKEN=x", encoding="utf-8")
    (own_folder / "notes.txt").write_text("not ours", encoding="utf-8")
    home.forget_everything()
    assert [path.name for path in own_folder.iterdir()] == ["notes.txt"]
    (own_folder / "notes.txt").unlink()
    home.forget_everything()
    assert not own_folder.exists()
