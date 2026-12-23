"""The few Telegram calls lapbot needs.

The address of every call contains the bot's token, and the errors of an HTTP
library quote that address. So nothing from that library leaves this file:
what comes out is a TelegramError with a sentence that is safe to log.
"""

from __future__ import annotations

import time
from email.utils import parsedate_to_datetime

import requests

OFFICIAL_API = "https://api.telegram.org"
CONNECT_TIMEOUT = 10.0
ANSWER_TIMEOUT = 15.0

UNAUTHORIZED = 401
NOT_FOUND = 404
CONFLICT = 409

# The most messages that fit in one answer. With this many, more may be waiting.
BATCH = 100


class TelegramError(RuntimeError):
    def __init__(self, reason: str, code: int = 0, retry_after: float = 0) -> None:
        super().__init__(reason)
        self.code = code  # 0 when Telegram could not be reached at all
        self.retry_after = retry_after

    @property
    def bad_token(self) -> bool:
        return self.code in (UNAUTHORIZED, NOT_FOUND)


class Telegram:
    def __init__(
        self,
        token: str,
        api: str = OFFICIAL_API,
        session: requests.Session | None = None,
    ) -> None:
        self._base = f"{api.rstrip('/')}/bot{token}"
        self._session = session or requests.Session()
        self._ahead = 0.0

    def now(self) -> float:
        """The time by Telegram's clock, the one that stamps the messages.
        A laptop with a dead clock battery may think it is 2015."""
        return time.time() + self._ahead

    def me(self) -> dict:
        return self._call("getMe")

    def updates(self, offset: int, wait: int) -> list[dict]:
        """Messages from `offset` on. Asking for an offset also tells Telegram
        to forget everything before it. With nothing new, the line stays open
        for `wait` seconds."""
        return self._call(
            "getUpdates",
            answer_within=wait + ANSWER_TIMEOUT,
            offset=offset,
            timeout=wait,
            allowed_updates=["message"],
        )

    def send(self, chat: int, text: str) -> None:
        self._call("sendMessage", chat_id=chat, text=text)

    def set_commands(self, chat: int, commands: dict[str, str]) -> None:
        """Fill the menu button, in this one chat only."""
        self._call(
            "setMyCommands",
            commands=[
                {"command": name, "description": what}
                for name, what in commands.items()
            ],
            scope={"type": "chat", "chat_id": chat},
        )

    def webhook(self) -> str:
        """Where this bot sends its messages today. Empty when it is free."""
        return self._call("getWebhookInfo").get("url", "")

    def drop_webhook(self) -> None:
        self._call("deleteWebhook")

    def _call(
        self, method: str, answer_within: float = ANSWER_TIMEOUT, **values: object
    ):
        try:
            response = self._session.post(
                f"{self._base}/{method}",
                json=values,
                timeout=(CONNECT_TIMEOUT, answer_within),
            )
        except requests.RequestException as exc:
            reason = f"could not reach Telegram ({type(exc).__name__})"
            raise TelegramError(reason) from None
        self._set_clock(response)
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            # A hotel login page, or a proxy with something to say.
            reason = f"no usable answer from Telegram (HTTP {response.status_code})"
            raise TelegramError(reason)
        if not body.get("ok"):
            raise TelegramError(
                str(body.get("description") or "Telegram said no"),
                int(body.get("error_code") or response.status_code),
                float((body.get("parameters") or {}).get("retry_after") or 0),
            )
        return body.get("result")

    def _set_clock(self, response: requests.Response) -> None:
        try:
            stamp = parsedate_to_datetime(response.headers.get("Date", ""))
        except (TypeError, ValueError):
            return
        self._ahead = stamp.timestamp() - time.time()
