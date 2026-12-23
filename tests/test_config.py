from __future__ import annotations

import pytest

from lapbot.config import (
    Config,
    ConfigError,
    NotSetUp,
    load_dotenv,
    normalise_process,
)

REQUIRED = {
    "LAPBOT_TOKEN": "123:abc",
    "LAPBOT_OWNER": "42",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in (
        "LAPBOT_TOKEN",
        "LAPBOT_OWNER",
        "LAPBOT_NAME",
        "LAPBOT_PRACTICE",
        "TELEGRAM_API_URL",
        "DEVICE_NAME",
        "IDLE_THRESHOLD_SECONDS",
        "DOWNLOAD_THRESHOLD_KBPS",
        "SHUTDOWN_GRACE_SECONDS",
        "RENDER_PROCESSES",
        "TRACKED_APPS",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(key, raising=False)


def test_nothing_at_all_means_the_first_run():
    with pytest.raises(NotSetUp, match="lapbot setup"):
        Config.from_env()


def test_a_bot_and_an_owner_are_enough(monkeypatch):
    monkeypatch.setenv("LAPBOT_TOKEN", "123:abc")
    monkeypatch.setenv("LAPBOT_OWNER", "42")
    config = Config.from_env()
    assert config.bot_token == "123:abc"
    assert config.owner_id == 42


@pytest.mark.parametrize("owner", ["", "mira", "-5"])
def test_a_bot_without_an_owner_would_obey_nobody(monkeypatch, owner):
    monkeypatch.setenv("LAPBOT_TOKEN", "123:abc")
    monkeypatch.setenv("LAPBOT_OWNER", owner)
    with pytest.raises(ConfigError, match="no owner"):
        Config.from_env()


@pytest.mark.parametrize(
    ("value", "practice"), [("1", True), ("0", False), ("", False)]
)
def test_practice(monkeypatch, value, practice):
    monkeypatch.setenv("LAPBOT_PRACTICE", value)
    assert Config.from_env(need_account=False).practice is practice


@pytest.mark.parametrize("value", ["nonsense", "0", "-5"])
def test_bad_numbers_fail_loudly_instead_of_silently(monkeypatch, value):
    for key, val in REQUIRED.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("SHUTDOWN_GRACE_SECONDS", value)

    with pytest.raises(ConfigError, match="SHUTDOWN_GRACE_SECONDS"):
        Config.from_env()


def test_process_lists_are_normalised_on_the_way_in(monkeypatch):
    for key, val in REQUIRED.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("TRACKED_APPS", "Chrome.exe, STEAM , code")

    assert Config.from_env().tracked_apps == ("chrome", "steam", "code")


def test_dotenv_fills_gaps_but_never_overrides_the_real_environment(
    monkeypatch, tmp_path
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# a comment\n"
        "LAPBOT_OWNER=1\n"
        'LAPBOT_TOKEN="file-token"\n'
        "\n"
        "not a pair\n"
    )
    monkeypatch.setenv("LAPBOT_OWNER", "42")

    load_dotenv(env_file)

    config = Config.from_env()
    assert config.owner_id == 42
    assert config.bot_token == "file-token"  # quotes stripped


def test_missing_dotenv_is_not_an_error(tmp_path):
    load_dotenv(tmp_path / "nope.env")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Chrome.exe", "chrome"),
        ("Google Chrome", "google chrome"),
        ("  FFMPEG ", "ffmpeg"),
    ],
)
def test_normalise_process(raw, expected):
    assert normalise_process(raw) == expected
