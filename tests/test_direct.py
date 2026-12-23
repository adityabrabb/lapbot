"""The Telegram-only loop. Mostly about when it must not power off."""

from __future__ import annotations

import dataclasses

import pytest
from conftest import FakeClock, FakePlatform, FakeTelegram

from lapbot.direct import (
    BAD_TOKEN_PAUSE,
    LONG_POLL,
    LONGEST_PAUSE,
    STALE_AFTER,
    STILL_ON_AFTER,
    DirectAgent,
)
from lapbot.probes import StatusProbe
from lapbot.telegram import BATCH, TelegramError

OWNER = 7
OFFLINE = TelegramError("could not reach Telegram (ConnectionError)")


class Bench:
    """An agent with everything around it replaced, and a clock to turn."""

    def __init__(self, cfg):
        self.config = dataclasses.replace(cfg, bot_token="1:x", owner_id=OWNER)
        self.platform = FakePlatform()
        self.telegram = FakeTelegram()
        self.clock = FakeClock()
        self.received = 0
        probe = StatusProbe(
            self.config,
            self.platform,
            process_names=lambda: {"chrome.exe"},
            bytes_received=lambda: self.received,
            battery=lambda: (34, True),
            clock=self.clock,
        )
        self.agent = DirectAgent(
            self.config, self.platform, self.telegram, probe,
            clock=self.clock, sleep=self.wait,
        )

    def wait(self, seconds: float) -> None:
        self.clock.advance(seconds)
        self.telegram.time += seconds

    def hear(self, *texts, **details) -> list[str]:
        """Let these messages arrive in one go. Returns the answers."""
        self.telegram.batches.append(
            [self.telegram.message(text, **details) for text in texts]
        )
        return self.quiet()

    def quiet(self) -> list[str]:
        """One pass with whatever is waiting. Returns the answers."""
        before = len(self.telegram.sent)
        self.agent.tick()
        return self.telegram.sent[before:]


@pytest.fixture
def bench(cfg) -> Bench:
    return Bench(cfg)


# ---- status ----------------------------------------------------------------
def test_status_says_what_the_laptop_is_doing(bench):
    assert bench.hear("/status") == [
        "🟢 active (editor) · running: chrome · battery 34% discharging [test-laptop]"
    ]


def test_status_measures_the_speed_now_and_not_since_yesterday(bench):
    """A night without questions must not water down the download speed."""
    bench.wait(8 * 3600)
    start = bench.received

    def one_busy_second(seconds):
        bench.wait(seconds)
        bench.received = start + int(2048 * 1024 * seconds)

    bench.agent._sleep = one_busy_second
    assert "downloading (2.0 MB/s)" in bench.hear("/status")[0]


def test_many_taps_on_status_get_one_answer(bench):
    assert len(bench.hear("/status", "/status", "/status", age=3600)) == 1


def test_a_failing_measurement_is_an_answer_too(bench):
    bench.platform.idle_seconds = lambda: 1 / 0
    assert bench.hear("/status")[0].startswith("⚠️ On, but I could not look around")


def test_anything_else_gets_the_list_of_commands(bench):
    for text in ("/start", "hello", "shutdown is broken"):
        assert "/shutdown: power it off, 30s after you ask" in bench.hear(text)[0]
    assert bench.platform.shutdown_calls == 0


# ---- who is asking -----------------------------------------------------------
def test_strangers_get_silence(bench):
    assert bench.hear("/shutdown", "/status", sender=8) == []
    bench.wait(60)
    assert bench.quiet() == []
    assert bench.platform.shutdown_calls == 0


def test_a_stranger_cannot_hold_back_the_shutdown(bench):
    """Whoever knows the bot's name can send it messages without end."""
    bench.hear("/shutdown")
    bench.wait(31)
    assert bench.hear("hello", sender=8) == ["💤 Powering off now."]


def test_a_full_batch_may_hide_a_cancel_behind_it(bench):
    bench.hear("/shutdown")
    bench.wait(31)
    assert bench.hear(*["spam"] * BATCH, sender=8) == []
    assert "Cancelled" in bench.hear("/cancel")[0]
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


def test_the_owner_is_not_obeyed_in_a_group(bench):
    assert bench.hear("/shutdown", kind="group") == []


@pytest.mark.parametrize(
    "update",
    [
        {"update_id": 1},
        {"update_id": 1, "message": {}},
        {"update_id": 1, "message": {"from": {"id": OWNER}}},
        {
            "update_id": 1,
            "message": {
                "from": {"id": OWNER},
                "chat": {"id": OWNER, "type": "private"},
                "date": 0,
                "photo": [],
            },
        },
    ],
)
def test_odd_messages_do_no_harm(bench, update):
    bench.telegram.batches.append([update])
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


# ---- shutting down -----------------------------------------------------------
def test_shutdown_waits_for_the_countdown(bench):
    assert "Powering off in 30s" in bench.hear("/shutdown")[0]
    bench.wait(29)
    bench.quiet()
    assert bench.platform.shutdown_calls == 0

    bench.wait(1)
    assert bench.quiet() == ["💤 Powering off now."]
    assert bench.platform.shutdown_calls == 1


def test_status_mentions_the_countdown(bench):
    bench.hear("/shutdown")
    bench.wait(9)
    assert "shutting down in 20s" in bench.hear("/status")[0]


def test_cancel_stops_the_countdown_for_good(bench):
    bench.hear("/shutdown")
    bench.wait(10)
    assert "Cancelled" in bench.hear("/cancel")[0]
    bench.wait(300)
    assert bench.quiet() == []
    assert bench.platform.shutdown_calls == 0


def test_shutdown_and_cancel_in_one_go(bench):
    answers = bench.hear("/shutdown", "/cancel")
    assert ["Powering off" in answers[0], "Cancelled" in answers[1]] == [True, True]
    bench.wait(60)
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


def test_a_cancel_at_the_last_moment_wins(bench):
    """The countdown is over, but Telegram still has something for us."""
    bench.hear("/shutdown")
    bench.wait(31)
    assert "Cancelled" in bench.hear("/cancel")[0]
    assert bench.platform.shutdown_calls == 0


def test_it_only_powers_off_after_telegram_had_nothing_more(bench):
    """An empty answer also means Telegram has forgotten the /shutdown. If it
    had not, the laptop would read it again after the restart."""
    bench.hear("/shutdown")
    bench.wait(31)
    bench.hear("/status")
    assert bench.platform.shutdown_calls == 0
    bench.quiet()
    assert bench.platform.shutdown_calls == 1
    assert bench.telegram.asked[-1][0] == 103  # one past the last message


def test_asking_twice_does_not_restart_the_countdown(bench):
    bench.hear("/shutdown")
    bench.wait(20)
    assert "10s to go" in bench.hear("/shutdown")[0]
    bench.wait(10)
    bench.quiet()
    assert bench.platform.shutdown_calls == 1


def test_a_shutdown_from_last_night_is_only_mentioned(bench):
    answer = bench.hear("/shutdown", age=8 * 3600)[0]
    assert "8h ago" in answer and "left the laptop on" in answer
    bench.wait(60)
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


def test_an_old_cancel_still_counts(bench):
    """Sent in time, but the wifi was gone when it was."""
    bench.hear("/shutdown")
    bench.wait(STALE_AFTER + 40)
    assert "Cancelled" in bench.hear("/cancel", age=STALE_AFTER + 10)[0]
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


def test_sleeping_through_the_countdown_leaves_the_laptop_on(bench):
    """Lid closed after /shutdown, opened again the next morning."""
    bench.hear("/shutdown")
    bench.clock.advance(31)  # on Linux this clock stands still during sleep
    bench.telegram.time += 9 * 3600
    assert "left the laptop on" in bench.quiet()[0]
    bench.wait(60)
    assert bench.quiet() == []
    assert bench.platform.shutdown_calls == 0


def test_no_powering_off_without_a_connection(bench):
    bench.hear("/shutdown")
    bench.wait(31)
    bench.telegram.batches.append(OFFLINE)
    with pytest.raises(TelegramError):
        bench.agent.tick()
    assert bench.platform.shutdown_calls == 0


def test_a_lost_answer_does_not_lose_the_cancel_behind_it(bench):
    bench.telegram.deaf = True
    bench.hear("/shutdown", "/status", "/cancel")
    bench.telegram.deaf = False
    bench.wait(60)
    bench.quiet()
    assert bench.platform.shutdown_calls == 0


def test_a_refused_shutdown_is_reported(bench):
    class Refused(RuntimeError):
        stderr = b"Not authorized to send Apple events to System Events.\n"

    def refuse():
        raise Refused("exit status 1")

    bench.platform.shutdown = refuse
    bench.hear("/shutdown")
    bench.wait(30)
    assert "Not authorized to send Apple events" in bench.quiet()[-1]
    # And it is over: the next pass does not try again.
    assert bench.quiet() == []


def test_a_shutdown_that_gets_stuck_is_reported_once(bench):
    bench.hear("/shutdown")
    bench.wait(30)
    bench.quiet()
    assert bench.hear("/cancel") == ["Too late, it is already powering off."]
    bench.wait(STILL_ON_AFTER)
    assert "Still on" in bench.quiet()[0]
    assert bench.quiet() == []
    # It can be asked again.
    assert "Powering off in 30s" in bench.hear("/shutdown")[0]


def test_a_practice_run_never_powers_off(cfg):
    bench = Bench(dataclasses.replace(cfg, practice=True))
    bench.hear("/shutdown")
    bench.wait(30)
    assert "Practice run" in bench.quiet()[0]
    assert bench.platform.shutdown_calls == 0


# ---- the line to Telegram ----------------------------------------------------
def test_the_line_stays_open_until_the_countdown_ends(bench):
    bench.quiet()
    assert bench.telegram.asked[-1][1] == LONG_POLL
    bench.hear("/shutdown")
    bench.wait(20)
    bench.quiet()
    assert bench.telegram.asked[-1][1] == 10


def test_every_message_is_asked_for_once(bench):
    bench.hear("/status", "/status")
    bench.quiet()
    assert bench.telegram.asked[-1][0] == 103


@pytest.mark.parametrize(
    ("trouble", "failures", "pause"),
    [
        (OFFLINE, 1, 2),
        (OFFLINE, 5000, LONGEST_PAUSE),
        (ValueError("a bug"), 1, 2),
        (TelegramError("Too Many Requests", 429, retry_after=17), 1, 17),
        (TelegramError("Unauthorized", 401), 1, BAD_TOKEN_PAUSE),
        # Seen for a moment after every restart, so the first pause is short.
        (TelegramError("Conflict", 409), 1, 2),
    ],
)
def test_pauses_after_trouble(trouble, failures, pause):
    assert DirectAgent._pause(trouble, failures) == pause


def test_the_loop_survives_trouble_and_reports_it_once(bench, caplog):
    class Enough(BaseException):
        """Ends the loop, which nothing else does."""

    pauses = []

    def pause(seconds):
        pauses.append(seconds)
        if len(pauses) == 4:
            raise Enough

    bench.agent._sleep = pause
    bench.telegram.batches = [OFFLINE, OFFLINE, OFFLINE, TelegramError("no", 401)]
    with pytest.raises(Enough):
        bench.agent.run()
    assert pauses == [2, 4, 8, BAD_TOKEN_PAUSE]
    errors = [r.message for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 2
    assert "lapbot setup" in errors[1]
