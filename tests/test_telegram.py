"""The calls to Telegram, and above all that the token never gets out."""

from __future__ import annotations

import time
import traceback
from email.utils import formatdate

import pytest
import requests

from lapbot.telegram import Telegram, TelegramError

TOKEN = "123456789:AAFakeFakeFakeFakeFakeFakeFakeFakeFak"


class Answer:
    def __init__(self, code: int, body: object, date: str = "") -> None:
        self.status_code = code
        self.headers = {"Date": date}
        self._body = body

    def json(self) -> object:
        if isinstance(self._body, str):
            raise ValueError("not JSON")
        return self._body


class Line:
    """Stands in for a requests session."""

    def __init__(self, outcome: Answer | Exception) -> None:
        self._outcome = outcome

    def post(self, url: str, **_more: object) -> Answer:
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def failure(outcome: Answer | Exception) -> TelegramError:
    with pytest.raises(TelegramError) as caught:
        Telegram(TOKEN, session=Line(outcome)).me()
    return caught.value


def test_the_token_never_shows_up_in_an_error():
    """The library quotes the address, and the token is part of it."""
    lost = requests.ConnectionError(f"Max retries exceeded: /bot{TOKEN}/getMe")
    error = failure(lost)
    everything = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    assert "could not reach Telegram" in str(error)
    assert TOKEN not in everything


def test_a_wrong_token_is_told_from_a_wrong_network():
    wrong = Answer(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
    assert failure(wrong).bad_token
    # A hotel's login page answers 404 as well, but not in JSON.
    assert not failure(Answer(404, "<html>Welcome to the hotel")).bad_token
    assert not failure(requests.Timeout()).bad_token


def test_telegram_says_how_long_to_wait():
    busy = {
        "ok": False,
        "error_code": 429,
        "description": "Too Many Requests",
        "parameters": {"retry_after": 17},
    }
    assert failure(Answer(429, busy)).retry_after == 17


def test_the_time_is_telegrams_time():
    """This laptop's clock may be years off. Its messages would look old."""
    later = time.time() + 86_400
    answer = Answer(200, {"ok": True, "result": {}}, formatdate(later, usegmt=True))
    telegram = Telegram(TOKEN, session=Line(answer))
    telegram.me()
    assert telegram.now() == pytest.approx(later, abs=2)
