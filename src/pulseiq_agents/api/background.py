"""The app's own task set for summaries started by Summarise now (expert ruling X71).

Not Starlette's per-request background tasks: uvicorn waits for those (up to its 10-second grace)
before it stops, and a summary can take a minute. These run beside the requests instead:

* at most ``CallSummary:MaxRunningSummaries`` run at once; the rest wait their turn;
* :meth:`BackgroundSummaries.shutdown`, called when the app stops, cancels every one and waits for
  them. A cancelled summary writes nothing, so its claim times out and the call becomes startable
  again (technical notes v0.4, section 6). A model call cut off this way writes no run row: the
  known gap the expert accepted (X71).
* An unexpected error in a task is logged by type and place, never its message.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

from pulseiq_agents.platform.logs import error_fields

_log = logging.getLogger(__name__)


class BackgroundSummaries:
    """See the module docstring."""

    def __init__(self, max_running: int) -> None:
        self._slots = asyncio.Semaphore(max_running)
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = False

    @property
    def running(self) -> int:
        """Tasks started and not yet finished (running or waiting for a slot)."""
        return len(self._tasks)

    def start(self, work: Coroutine[Any, Any, None], name: str) -> asyncio.Task[None]:
        """Start ``work`` once a slot is free."""
        if self._closing:
            work.close()
            raise RuntimeError("the service is stopping")
        task = asyncio.create_task(self._in_a_slot(work), name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _in_a_slot(self, work: Coroutine[Any, Any, None]) -> None:
        try:
            async with self._slots:
                await work
        except asyncio.CancelledError:
            work.close()  # never started if cancelled while waiting for a slot
            raise
        except Exception as error:  # noqa: BLE001 - the task must not die silently
            _log.error("Background summary failed", extra=error_fields(error))

    async def shutdown(self, timeout_seconds: float = 5.0) -> int:
        """Cancel every task and wait for them (at most ``timeout_seconds``). Returns how many."""
        self._closing = True
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout_seconds)
            _log.warning(
                "Stopping: summaries in progress were cancelled; their claims will time out",
                extra={"cancelled_summaries": len(tasks)},
            )
        return len(tasks)
