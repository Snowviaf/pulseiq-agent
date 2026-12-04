"""Retention purge of ``pulseiq_agents_run`` (agreed trigger: Stage 0 reply section 7).

No timer and no polling. A purge starts:

1. once at service start-up, after the database check;
2. after a run row is written, if this process has not started one in the last 24 hours;
3. when DevOps run ``pulseiq-agents purge``.

It deletes rows older than ``Retention:RunDays`` in batches of ``Retention:PurgeBatchSize``, one
short transaction each, until a batch deletes nothing. Small batches keep MSSQL clear of lock
escalation and keep the log small on SQL Express. ``RunDays`` of zero or less purges nothing.

Two purges at once (the service and a command-line job) are harmless: deleting old rows gives the
same result however often it runs.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from pulseiq_agents.platform.clock import Clock
from pulseiq_agents.platform.config import RetentionSettings
from pulseiq_agents.platform.db.register import RunRegister

_log = logging.getLogger(__name__)
_MIN_INTERVAL = timedelta(hours=24)


class RetentionPurger:
    """Starts purges on a background thread, at most once a day per process."""

    def __init__(self, register: RunRegister, settings: RetentionSettings, clock: Clock) -> None:
        self._register = register
        self._settings = settings
        self._clock = clock
        self._lock = threading.Lock()
        self._last_started: datetime | None = None
        self._thread: threading.Thread | None = None

    def start_if_due(self) -> bool:
        """Start a purge in the background unless one started in the last 24 hours."""
        if self._settings.run_days <= 0:
            return False
        with self._lock:
            now = self._clock()
            if self._last_started is not None and now - self._last_started < _MIN_INTERVAL:
                return False
            self._last_started = now
            self._thread = threading.Thread(
                target=self._run_logged, name="retention-purge", daemon=True
            )
            self._thread.start()
        return True

    def wait(self, timeout_seconds: float | None = None) -> None:
        """Wait for a running purge, so a short-lived command does not exit in the middle of one."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout_seconds)

    def run_now(self) -> int:
        """Purge now, on this thread. Returns how many rows were deleted."""
        if self._settings.run_days <= 0:
            _log.warning("Retention purge skipped: Retention:RunDays is zero or less")
            return 0
        cutoff = self._clock() - timedelta(days=self._settings.run_days)
        total = 0
        while True:
            deleted = self._register.purge_batch_blocking(cutoff, self._settings.purge_batch_size)
            total += deleted
            if deleted == 0:
                break
        _log.info(
            "Retention purge finished",
            extra={
                "rows_deleted": total,
                "cutoff_utc": cutoff.isoformat(),
                "run_days": self._settings.run_days,
            },
        )
        return total

    def _run_logged(self) -> None:
        try:
            self.run_now()
        except Exception as error:  # noqa: BLE001 - a failed purge is retried next time; never fatal
            _log.warning(
                "Retention purge failed; will try again later",
                extra={"error_type": type(error).__name__},
            )
