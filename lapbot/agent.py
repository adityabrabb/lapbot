"""The relay loop: measure, push to Supabase, and shut down if asked nicely.

For the normal way, without Supabase, see direct.py.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time
from typing import Callable

from . import __version__
from .config import Config
from .platforms import Platform
from .probes import Status, StatusProbe
from .store import SupabaseStore

log = logging.getLogger("lapbot")

# While a shutdown is counting down we poll faster, so a cancel lands inside
# the window instead of a tick and a half later.
PENDING_POLL_INTERVAL = 3.0


class Agent:
    def __init__(
        self,
        config: Config,
        platform: Platform,
        store: SupabaseStore,
        probe: StatusProbe,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._platform = platform
        self._store = store
        self._probe = probe
        self._clock = clock
        self._pending_until: float | None = None
        self._stop = threading.Event()
        self._consecutive_errors = 0

    # ---- lifecycle -------------------------------------------------------
    @property
    def pending(self) -> bool:
        return self._pending_until is not None

    def request_stop(self, *_signal_args: object) -> None:
        log.info("stop requested, finishing this tick")
        self._stop.set()

    # ---- one pass --------------------------------------------------------
    def tick(self) -> bool:
        """Measure once. Returns False when the machine is on its way down."""
        status = self._probe.sample()
        requested = self._store.shutdown_requested()
        now = self._clock()

        if not self.pending:
            if requested:
                self._pending_until = now + self._config.shutdown_grace
                log.warning(
                    "shutdown requested — powering off in %.0fs "
                    "(send /cancel to call it off)",
                    self._config.shutdown_grace,
                )
        elif not requested:
            # The flag went back to false while we were counting down, which
            # is exactly what /cancel does. Stand down.
            self._pending_until = None
            log.info("shutdown cancelled")
        elif now >= self._pending_until:
            # Clear the flag *before* powering off, so the machine doesn't
            # come back up, read a stale true and immediately die again.
            self._store.clear_shutdown()
            self._push(status, "shutting down")
            log.warning("powering off now")
            self._platform.shutdown()
            return False

        note = None
        if self.pending:
            note = f"shutting down in {max(0, int(self._pending_until - now))}s"
        self._push(status, note)
        return True

    def _push(self, status: Status, note: str | None) -> None:
        status = dataclasses.replace(status, note=note)
        self._store.push_status(status, self._platform.name)
        log.info("%s", status.summary())

    # ---- the loop --------------------------------------------------------
    def _interval(self) -> float:
        base = PENDING_POLL_INTERVAL if self.pending else self._config.poll_interval
        if self._consecutive_errors:
            # Back off when Supabase or the network is unhappy, up to a
            # minute, so a laptop on hotel wifi isn't retrying every 15s.
            base = min(60.0, base * 2 ** min(self._consecutive_errors, 4))
        return base

    def run(self) -> int:
        log.info("lapbot %s on %s", __version__, self._platform.describe())
        log.info(
            "device %s, polling every %.0fs",
            self._config.device_name,
            self._config.poll_interval,
        )
        while not self._stop.is_set():
            try:
                if not self.tick():
                    return 0
                self._consecutive_errors = 0
            except Exception as exc:  # noqa: BLE001 - the loop has to survive
                self._consecutive_errors += 1
                log.error("tick failed (%s): %s", type(exc).__name__, exc)
            self._stop.wait(self._interval())

        self._farewell()
        return 0

    def _farewell(self) -> None:
        """Say we're going, so /status doesn't show a stale "active" forever."""
        try:
            self._store.push_status(
                Status(state="offline", note="agent stopped"), self._platform.name
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("could not post the goodbye status: %s", exc)
