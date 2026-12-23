"""The first run: a bot, a phone, and a place at login.

Whoever scans the code on the laptop's screen becomes the owner. The code is
random and works once, so knowing the bot's name is not enough to get in.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from urllib.parse import urlparse

from . import __version__, background, home, qr
from .config import Config
from .direct import COMMANDS, explain, help_text
from .platforms import detect
from .telegram import OFFICIAL_API, Telegram, TelegramError

TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")

# Without the letters and numbers that people mix up: I, L, O, 0 and 1.
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8

WAIT_FOR_PHONE = 600.0
# Short questions, so that Ctrl+C is noticed soon.
POLL = 2

MAKE_A_BOT = """\
1 of 3: make a bot

  Open BotFather in Telegram: https://t.me/BotFather
  On this laptop is easiest, because the token has to end up here.
  No Telegram on it? https://web.telegram.org

  Send /newbot and pick any name. The answer holds a token, like
  123456789:AAFexampleexampleexampleexample
"""


class SetupFailed(RuntimeError):
    pass


def run(stay: bool = False) -> bool:
    """Ask everything there is to ask. True when lapbot should go on in this
    window, because it does not run in the background. With `stay` that is
    settled, and the question is not asked."""
    print(f"lapbot {__version__}\n")
    config = Config.from_env(need_account=False)
    if config.bot_token and config.owner_id:
        name = config.bot_name or "your bot"
        if _yes(f"Already connected to {name}. Keep it?", default=True):
            return stay or not _offer_background(name)
        print()

    # Telegram gives each message to one program only, so a running copy would
    # take the one we are about to wait for.
    was_on = background.is_on()
    background.stop()
    try:
        name = _connect(config)
    except BaseException:
        if was_on:
            print("\nGoing on with the old bot.")
            background.start()
        raise
    return stay or not _offer_background(name)


# --------------------------------------------------------------------------
# 1 and 2: the bot and the phone
# --------------------------------------------------------------------------
def _connect(config: Config) -> str:
    """Find the bot and its owner, and save both. Returns the bot's name."""
    print(MAKE_A_BOT)
    token, telegram, name = _ask_for_bot(config.telegram_api)
    owner = _wait_for_phone(telegram, name)
    print(f"  Connected to {owner.get('first_name') or 'your phone'}. ", end="")
    print("The bot obeys this account and nobody else.")

    values = {
        "LAPBOT_TOKEN": token,
        "LAPBOT_OWNER": str(owner["id"]),
        "LAPBOT_NAME": name,
    }
    if config.telegram_api != OFFICIAL_API:
        values["TELEGRAM_API_URL"] = config.telegram_api
    home.save_settings(values)
    os.environ.update(values)

    # The bot works without these two, so they may fail.
    greeting = f"✅ Connected to {config.device_name}.\n\n"
    try:
        telegram.send(owner["id"], greeting + help_text(config.shutdown_grace))
        telegram.set_commands(owner["id"], COMMANDS)
    except TelegramError as exc:
        print(f"  (Could not say hello: {explain(exc)})")
    return name


def _ask_for_bot(api: str) -> tuple[str, Telegram, str]:
    while True:
        pasted = input("Paste the token here: ").strip()
        if not pasted:
            continue
        # People paste the whole message, and that is fine.
        found = TOKEN.search(pasted)
        if not found:
            print("  No token in there. It is a number, a colon, and 35 letters.")
            continue
        telegram = Telegram(found.group(), api)
        try:
            name = "@" + telegram.me()["username"]
            if not _is_free(telegram, name):
                continue
        except TelegramError as exc:
            if exc.bad_token:
                print("  Telegram does not know this token. Copy all of it again.")
            else:
                print(f"  {explain(exc)}. Is this laptop online? Then try again.")
            continue
        print(f"  Found {name}\n")
        return found.group(), telegram, name


def _is_free(telegram: Telegram, name: str) -> bool:
    """A bot reports to one program. Ask before taking it from another."""
    url = telegram.webhook()
    if not url:
        return True
    other = urlparse(url).hostname or url
    print(f"  {name} already works for {other}. It would stop working there.")
    if _yes("  Take it over?", default=False):
        telegram.drop_webhook()
        return True
    print("  Then send /newbot to BotFather for another one.")
    return False


def _wait_for_phone(telegram: Telegram, name: str) -> dict:
    """Show the code, and return the person who sends it back."""
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
    link = f"https://t.me/{name[1:]}?start={code}"
    print("2 of 3: connect your phone\n")
    if qr.can_draw():
        print("  Point your phone's camera at this, and press START.\n")
        print(qr.draw(link))
        print(f"\n  Or open {link}")
    else:
        print(f"  Open this on your phone, and press START: {link}")
    print(f"  Or send {code} to {name}")
    print("\n  Waiting for your phone...")

    give_up = time.monotonic() + WAIT_FOR_PHONE
    next_update = 0
    told: set[int] = set()
    last_trouble = ""
    while time.monotonic() < give_up:
        try:
            updates = telegram.updates(next_update, POLL)
        except TelegramError as exc:
            if str(exc) != last_trouble:
                last_trouble = str(exc)
                print(f"  {explain(exc)}. Trying again...")
            time.sleep(POLL)
            continue
        for update in updates:
            next_update = update["update_id"] + 1
            message = update.get("message") or {}
            chat = message.get("chat") or {}
            words = str(message.get("text") or "").upper().split()
            if chat.get("type") != "private" or not words:
                continue
            if words[-1] == code:
                _forget_messages(telegram, next_update)
                return message["from"]
            if chat["id"] not in told:
                told.add(chat["id"])
                _ask_for_code(telegram, chat["id"])
    raise SetupFailed("No phone showed up. Run `lapbot setup` to try again.")


def _forget_messages(telegram: Telegram, next_update: int) -> None:
    """Tell Telegram we have read them, or the bot would answer them again."""
    try:
        telegram.updates(next_update, 0)
    except TelegramError:
        return


def _ask_for_code(telegram: Telegram, chat: int) -> None:
    text = (
        "Almost there. Scan the picture on the laptop's screen, or send me the "
        f"{CODE_LENGTH} letters below it."
    )
    try:
        telegram.send(chat, text)
    except TelegramError:
        return


# --------------------------------------------------------------------------
# 3: a place at login
# --------------------------------------------------------------------------
def _offer_background(name: str) -> bool:
    """Returns whether lapbot now runs in the background."""
    print("\n3 of 3: keep it running\n")
    works = False
    if _yes("  Start lapbot whenever you log in?", default=True):
        try:
            background.start()
            works = True
        except background.BackgroundError as exc:
            print(f"  That did not work: {exc}")
    if works:
        print("  It is running. You can close this window.")
    else:
        background.stop()
        print("  Then it works while this window is open. Ctrl+C stops it.")
    advice = detect().advice()
    if advice:
        print(f"\n  {advice}")
    print(f"\nNow send /status to {name} from your phone.\n")
    return works


def _yes(question: str, default: bool) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        answer = input(f"{question} {hint} ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  Please type y or n.")
