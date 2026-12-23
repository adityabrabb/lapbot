"""The `lapbot` command."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import __version__, background, home, wizard
from .agent import Agent
from .config import Config, ConfigError, NotSetUp, load_dotenv
from .direct import DirectAgent
from .platforms import UnsupportedPlatform, detect
from .probes import StatusProbe
from .store import SupabaseStore
from .telegram import Telegram

LOG_BYTES = 200_000
NEEDS_KEYBOARD = "The setup asks questions. Run `lapbot setup` in a terminal."

USAGE = """\
  lapbot             set up the first time, then run in this window
  lapbot start       run in the background, now and after every login
  lapbot stop        stop that
  lapbot setup       connect another phone or another bot
  lapbot uninstall   stop, and forget the bot
"""


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    _never_fail_to_print()
    # Until the log is set up it stays quiet, and out of the setup's questions.
    logging.getLogger("lapbot").addHandler(logging.NullHandler())
    if args.home:
        os.environ["LAPBOT_HOME"] = os.path.abspath(args.home)
    load_dotenv(args.env_file or _settings_path())
    if args.practice:
        if args.command:
            print("Practice happens in this window: lapbot --practice", file=sys.stderr)
            return 2
        os.environ["LAPBOT_PRACTICE"] = "1"
    try:
        return _do(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    except (UnsupportedPlatform, background.BackgroundError, wizard.SetupFailed) as exc:
        print(exc, file=sys.stderr)
        return 3
    except EOFError:
        print(f"\n{NEEDS_KEYBOARD}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lapbot",
        usage="lapbot [setup | start | stop | uninstall] [options]",
        description="Check on your laptop and shut it down from Telegram.",
        epilog=USAGE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["setup", "start", "stop", "uninstall"],
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--version", action="version", version=f"lapbot {__version__}")
    parser.add_argument(
        "--practice",
        action="store_true",
        help="do everything except really powering off",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="print what lapbot can see on this laptop, then exit",
    )
    parser.add_argument("--once", action="store_true", help="look once and exit")
    parser.add_argument(
        "--home",
        metavar="FOLDER",
        help="keep everything there instead of in ~/.lapbot, for a second bot",
    )
    parser.add_argument("--env-file", help="defaults to settings.env in that folder")
    # What starts at login uses this: ask nothing, and log to a file.
    parser.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def _do(args: argparse.Namespace) -> int:
    if args.probe:
        return _probe()
    if args.command == "setup":
        return _setup(args)
    if args.command == "start":
        name = Config.from_env().bot_name
        background.start()
        print(f"lapbot is running, and will start at login. {name}".rstrip())
        return 0
    if args.command == "stop":
        return _stop()
    if args.command == "uninstall":
        return _uninstall()
    try:
        config = Config.from_env()
    except NotSetUp:
        if args.background or not _somebody_is_there():
            raise
        return _setup(args)
    return _run(config, args)


def _setup(args: argparse.Namespace) -> int:
    if wizard.run(stay=args.practice):
        return _run(Config.from_env(), args)
    return 0


def _stop() -> int:
    was_on = background.is_on()
    was_running = background.stop()
    if was_on:
        # The installers look for the word "login", to start it again after an
        # update, but only for those who had it that way.
        print("Stopped. It will not start at login any more.")
    else:
        print("Stopped." if was_running else "It was not running.")
    return 0


def _uninstall() -> int:
    background.stop()
    home.forget_everything()
    print("Stopped, and forgot the bot.")
    print("To remove the program: uv tool uninstall lapbot (or pip uninstall lapbot)")
    print("To delete the bot: send /deletebot to @BotFather")
    return 0


# --------------------------------------------------------------------------
# running
# --------------------------------------------------------------------------
def _run(config: Config, args: argparse.Namespace) -> int:
    lock = home.Lock()
    if not lock.take():
        print("lapbot is already running. `lapbot stop` stops it.")
        return 0
    _set_up_logging(config.log_level, to_file=args.background)
    platform = detect(config.practice)
    probe = StatusProbe(config, platform)
    if config.direct:
        telegram = Telegram(config.bot_token, config.telegram_api)
        agent = DirectAgent(config, platform, telegram, probe)
        if args.once:
            agent.tick()
            return 0
        return _wait_for(agent)

    relay = Agent(config, platform, SupabaseStore(config), probe)
    if args.once:
        relay.tick()
        return 0
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, relay.request_stop)
    return relay.run()


def _wait_for(agent: DirectAgent) -> int:
    """Run the agent on a thread of its own. Windows holds back Ctrl+C for as
    long as the line to Telegram is open, which would be half a minute."""
    worker = threading.Thread(target=agent.run, name="lapbot", daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(0.5)
    return 1  # it never ends by itself, so something went very wrong


def _set_up_logging(level: str, to_file: bool = False) -> None:
    if to_file:
        home.make_folder()
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            home.log_file(), maxBytes=LOG_BYTES, backupCount=1, encoding="utf-8"
        )
    else:
        handler = logging.StreamHandler(sys.stdout)
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%d %b %H:%M:%S" if to_file else "%H:%M:%S",
        handlers=[handler],
    )
    # It logs the address of a call, and in that address is the token.
    logging.getLogger("urllib3").setLevel(logging.CRITICAL)


def _probe() -> int:
    """Show what lapbot sees here, without a bot and without the network. The
    first thing to run when the status looks wrong."""
    _set_up_logging("INFO")
    platform = detect(practice=True)
    platform.refresh()
    idle = platform.idle_seconds()
    print(f"lapbot {__version__}")
    print(f"platform      : {platform.describe()}")
    print(f"idle seconds  : {'unavailable' if idle is None else format(idle, '.1f')}")
    print(f"foreground    : {platform.foreground_app() or 'unavailable'}")
    probe = StatusProbe(Config.from_env(need_account=False), platform)
    time.sleep(1)  # two looks at the network, or there is no speed to report
    print(f"status        : {probe.sample().summary()}")
    advice = platform.advice()
    if advice:
        print(f"\n{advice}")
    return 0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _settings_path() -> Path:
    """Our own file. Without one, the .env of a lapbot that runs from a clone,
    but never the .env of some other project we were started in."""
    own = home.settings_file()
    if not own.is_file() and Path("lapbot/__main__.py").is_file():
        return Path(".env")
    return own


def _somebody_is_there() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _never_fail_to_print() -> None:
    """A symbol an old console cannot show becomes a question mark."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
