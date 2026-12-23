"""The loop that needs nothing but Telegram.

The laptop asks Telegram for new messages and waits on the open line. So there
is no server, no webhook and no open port, and it works behind any router. The
price is that nobody answers while the laptop is off.

    /status     measure, then answer
    /shutdown   start a countdown, and power off when it ends
    /cancel     stop the countdown
"""

from __future__ import annotations

import dataclasses
import logging
import math
import time
from typing import Callable

from . import __version__
from .config import Config
from .platforms import Platform
from .probes import StatusProbe, human_duration
from .telegram import BATCH, CONFLICT, Telegram, TelegramError

log = logging.getLogger("lapbot")

# How long one question to Telegram stays open, in seconds.
LONG_POLL = 25

# Telegram keeps messages for a day. A /shutdown from last night must not turn
# off the laptop somebody has just opened, so an old one is only mentioned.
STALE_AFTER = 60.0

# A laptop that is still here this long after powering off is not going to.
STILL_ON_AFTER = 120.0

# The download speed is measured over this long.
MEASURE_FOR = 1.0

# Pauses after a failure grow up to a point. A bad token does not get better by
# itself, so there is no hurry.
LONGEST_PAUSE = 30.0
BAD_TOKEN_PAUSE = 300.0

COMMANDS = {
    "status": "what the laptop is doing",
    "shutdown": "power it off, after a countdown",
    "cancel": "call off the shutdown",
}

# Stands for "measure now". Measuring takes a second, so it waits until every
# message has been read, and happens once however often it was asked for.
MEASURE = "(measure)"


def help_text(grace: float) -> str:
    return (
        "/status: what the laptop is doing\n"
        f"/shutdown: power it off, {grace:.0f}s after you ask\n"
        "/cancel: call off the shutdown"
    )


def explain(exc: Exception) -> str:
    """What went wrong, with the way out where there is one."""
    if isinstance(exc, TelegramError):
        if exc.bad_token:
            return "Telegram no longer accepts the token. Run `lapbot setup`."
        if exc.code == CONFLICT:
            return (
                "another program is reading this bot's messages. Every laptop "
                f"needs a bot of its own. ({exc})"
            )
    return str(exc) or type(exc).__name__


class DirectAgent:
    def __init__(
        self,
        config: Config,
        platform: Platform,
        telegram: Telegram,
        probe: StatusProbe,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._config = config
        self._platform = platform
        self._telegram = telegram
        self._probe = probe
        self._clock = clock
        self._sleep = sleep
        self._next_update = 0
        # The end of the countdown by two clocks: ours to wait for it, and
        # Telegram's to notice that the laptop slept through it.
        self._due: float | None = None
        self._due_there = 0.0
        self._off_by: float | None = None

    # ---- the loop --------------------------------------------------------
    def run(self) -> None:
        log.info("lapbot %s on %s", __version__, self._platform.describe())
        self._look_once()
        failures = 0
        last_reason = ""
        while True:
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - the loop has to survive
                failures += 1
                # Said once. A night without wifi should not fill the log.
                reason = explain(exc)
                if reason != last_reason:
                    log.error("%s", reason)
                last_reason = reason
                self._sleep(self._pause(exc, failures))
            else:
                if failures:
                    log.info("connected again")
                failures = 0
                last_reason = ""

    def _look_once(self) -> None:
        """Measure at the start. macOS asks for its permissions now, while
        somebody is there to answer, instead of at the first /shutdown."""
        try:
            log.info("%s", self._probe.sample().summary())
        except Exception as exc:  # noqa: BLE001
            log.warning("could not measure: %s", exc)

    @staticmethod
    def _pause(exc: Exception, failures: int) -> float:
        if isinstance(exc, TelegramError):
            if exc.bad_token:
                return BAD_TOKEN_PAUSE
            if exc.retry_after:
                return exc.retry_after
        return min(LONGEST_PAUSE, 2.0 ** min(failures, 5))

    # ---- one pass --------------------------------------------------------
    def tick(self) -> None:
        """Wait for messages, obey them, and finish a countdown that is over."""
        updates = self._telegram.updates(self._next_update, self._patience())
        answers = []
        for update in updates:
            self._next_update = update["update_id"] + 1
            message = update.get("message") or {}
            if self._from_owner(message):
                answers.append(self._obey(message))
            else:
                log.warning("ignored a message from somebody else")

        # Everything is decided before anything is sent. An answer that fails
        # to go out can then never leave a /cancel unread behind it.
        for answer in dict.fromkeys(answers):
            self._say(self._status() if answer == MEASURE else answer)

        # Only another look that finds nothing from the owner proves that no
        # /cancel is waiting. By looking again we also made Telegram forget the
        # /shutdown. Otherwise it would come back after the restart, and turn
        # the laptop off once more.
        over = self._due is not None and self._clock() >= self._due
        if over and not answers and len(updates) < BATCH:
            self._power_off()
        if self._off_by is not None and self._clock() >= self._off_by:
            self._off_by = None
            self._say(
                "⚠️ Still on. Something is holding up the shutdown, often a "
                "program with unsaved work."
            )

    def _patience(self) -> int:
        """How long the next question may stay open."""
        if self._due is None:
            return LONG_POLL
        return min(LONG_POLL, self._seconds_left())

    def _seconds_left(self) -> int:
        return max(0, math.ceil(self._due - self._clock()))

    # ---- commands --------------------------------------------------------
    def _obey(self, message: dict) -> str:
        """Do what the message says and return the answer to it."""
        words = str(message.get("text") or "").lower().split()
        command = words[0].split("@")[0] if words else ""
        if command == "/status":
            return MEASURE
        if command == "/shutdown":
            return self._start_countdown(float(message.get("date") or 0))
        if command == "/cancel":
            return self._call_off()
        return help_text(self._config.shutdown_grace)

    def _from_owner(self, message: dict) -> bool:
        """The owner, in their own chat. In a group, others would read along."""
        sender = (message.get("from") or {}).get("id")
        kind = (message.get("chat") or {}).get("type")
        return sender == self._config.owner_id and kind == "private"

    def _start_countdown(self, sent_at: float) -> str:
        if self._off_by is not None:
            return "It is already powering off."
        if self._due is not None:
            left = self._seconds_left()
            return f"Already counting down, {left}s to go. /cancel stops it."
        age = self._telegram.now() - sent_at
        if age > STALE_AFTER:
            return (
                f"I could not hear you when you sent /shutdown {human_duration(age)} "
                "ago, so I left the laptop on. Send it again if you still want it."
            )
        grace = self._config.shutdown_grace
        self._due = self._clock() + grace
        self._due_there = self._telegram.now() + grace
        log.warning("shutdown requested, powering off in %.0fs", grace)
        return f"🔌 Powering off in {grace:.0f}s. Send /cancel if that was a mistake."

    def _call_off(self) -> str:
        """Always obeyed, however old the message is."""
        if self._off_by is not None:
            return "Too late, it is already powering off."
        if self._due is None:
            return "There was no shutdown to cancel."
        self._due = None
        log.info("shutdown cancelled")
        return "✋ Cancelled. The laptop stays on."

    def _power_off(self) -> None:
        late = self._telegram.now() - self._due_there
        self._due = None
        if late > STALE_AFTER:
            # Closed lid, or no wifi. Whoever is back now wants the laptop on.
            log.warning("lost contact during the countdown, staying on")
            self._say(
                "I lost contact during the countdown, so I left the laptop on. "
                "Send /shutdown again if you still want it."
            )
            return
        if self._config.practice:
            self._say("💤 This is where I would power off. (Practice run.)")
            return
        log.warning("powering off now")
        self._say("💤 Powering off now.")
        try:
            self._platform.shutdown()
        except Exception as exc:  # noqa: BLE001 - whatever it was, say so
            detail = _what_it_said(exc)
            log.error("could not power off: %s", detail)
            self._say(f"❌ The laptop would not power off: {detail}")
            return
        self._off_by = self._clock() + STILL_ON_AFTER

    def _status(self) -> str:
        try:
            self._platform.refresh()
            # The speed is the difference between two looks at a counter. The
            # last look may be from yesterday, so take a new one first.
            self._probe.download_kbps()
            self._sleep(MEASURE_FOR)
            status = self._probe.sample()
        except Exception as exc:  # noqa: BLE001 - an answer beats silence
            log.exception("could not measure")
            return f"⚠️ On, but I could not look around: {explain(exc)}"
        note = None
        if self._due is not None:
            note = f"shutting down in {self._seconds_left()}s"
        elif self._off_by is not None:
            note = "powering off"
        summary = dataclasses.replace(status, note=note).summary()
        log.info("%s", summary)
        return f"🟢 {summary} [{self._config.device_name}]"

    def _say(self, text: str) -> None:
        try:
            self._telegram.send(self._config.owner_id, text)
        except TelegramError as exc:
            log.error("could not answer: %s", explain(exc))


def _what_it_said(exc: Exception) -> str:
    """The words of the program that failed, when it had any."""
    said = getattr(exc, "stderr", None) or b""
    text = said.decode(errors="replace") if isinstance(said, bytes) else str(said)
    return text.strip() or str(exc)
