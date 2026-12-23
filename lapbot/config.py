"""Config, read from the environment (with an optional .env alongside it)."""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field
from pathlib import Path

from .telegram import OFFICIAL_API

# Process names are matched case-insensitively, with any .exe stripped, so one
# list works on all three platforms: "chrome" matches chrome.exe on Windows,
# chrome on Linux and "Google Chrome" on macOS.
DEFAULT_RENDER_PROCESSES = (
    "ffmpeg",
    "handbrake",
    "blender",
    "premiere pro",
    "afterfx",
    "resolve",
)
DEFAULT_TRACKED_APPS = (
    "chrome",
    "firefox",
    "steam",
    "code",
    "epicgameslauncher",
    "windowsterminal",
)


class ConfigError(RuntimeError):
    """Raised when the environment is missing or malformed."""


class NotSetUp(ConfigError):
    """Nothing is configured at all, so this is probably the first run."""


def normalise_process(name: str) -> str:
    """chrome.exe / Google Chrome / CHROME -> a comparable lowercase name."""
    name = name.strip().lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def load_dotenv(path: str | os.PathLike[str] = ".env") -> None:
    """Read KEY=VALUE lines into os.environ. Existing vars always win.

    Not python-dotenv, because this is a dozen lines.
    """
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), val)


def _env_text(key: str) -> str:
    return os.environ.get(key, "").strip()


def _env_float(key: str, default: float) -> float:
    raw = os.environ.get(key)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from None
    if value <= 0:
        raise ConfigError(f"{key} must be greater than 0, got {value}")
    return value


def _env_list(key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(key)
    if raw is None or raw.strip() == "":
        return tuple(normalise_process(item) for item in default)
    return tuple(normalise_process(part) for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Config:
    # The bot, and the one Telegram account it obeys.
    bot_token: str = ""
    owner_id: int = 0
    bot_name: str = ""
    telegram_api: str = OFFICIAL_API

    device_name: str = field(default_factory=socket.gethostname)

    idle_threshold: float = 300.0
    download_threshold_kbps: float = 500.0

    # How long between "/shutdown" arriving and the machine actually going
    # down. The bot keeps listening during this window, so /cancel calls it off.
    shutdown_grace: float = 30.0

    render_processes: tuple[str, ...] = DEFAULT_RENDER_PROCESSES
    tracked_apps: tuple[str, ...] = DEFAULT_TRACKED_APPS
    log_level: str = "INFO"

    # A practice run does everything except the last step.
    practice: bool = False

    @classmethod
    def from_env(cls, *, need_account: bool = True) -> Config:
        """Read everything. `need_account=False` is for looking at the machine
        only, which works without a bot."""
        token = _env_text("LAPBOT_TOKEN")
        owner = _env_text("LAPBOT_OWNER")
        if need_account:
            _check_account(token, owner)

        return cls(
            bot_token=token,
            owner_id=int(owner) if owner.isdigit() else 0,
            bot_name=_env_text("LAPBOT_NAME"),
            telegram_api=_env_text("TELEGRAM_API_URL") or OFFICIAL_API,
            device_name=_env_text("DEVICE_NAME") or socket.gethostname(),
            idle_threshold=_env_float("IDLE_THRESHOLD_SECONDS", 300.0),
            download_threshold_kbps=_env_float("DOWNLOAD_THRESHOLD_KBPS", 500.0),
            shutdown_grace=_env_float("SHUTDOWN_GRACE_SECONDS", 30.0),
            render_processes=_env_list("RENDER_PROCESSES", DEFAULT_RENDER_PROCESSES),
            tracked_apps=_env_list("TRACKED_APPS", DEFAULT_TRACKED_APPS),
            log_level=_env_text("LOG_LEVEL").upper() or "INFO",
            practice=_env_text("LAPBOT_PRACTICE") not in ("", "0"),
        )


def _check_account(token: str, owner: str) -> None:
    """Raise unless there is a bot, and somebody it obeys."""
    if not token:
        raise NotSetUp("lapbot is not set up yet. Run `lapbot setup`.")
    if not owner.isdigit():
        raise ConfigError(
            "there is a bot token but no owner. Run `lapbot setup` to "
            "connect your phone."
        )
