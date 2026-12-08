"""Who may poll which call: kept in memory, never in a table (technical notes v0.4, section 6, X58).

``callSummaryStatus`` answers only when the same user (token ``sub``, case ignored) had a 200 from
``callSummaryGet`` or a 202 from ``callSummarySummarise`` for that transcript within the window
(``CallSummary:PollWindowMinutes``). After a restart the record is empty: the poll answers 404 and
the UI re-reads ``callSummaryGet``, which checks the call again through Nova.CRM.Api.

Bounded: expired entries are dropped as new ones come, and past ``CallSummary:PollRecordSize`` the
oldest go first.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID


class PollRecord:
    """See the module docstring. Used from the event loop only, so it needs no lock."""

    def __init__(self, window: timedelta, max_entries: int, clock: Callable[[], datetime]):
        self._window = window
        self._max = max_entries
        self._clock = clock
        self._until: OrderedDict[tuple[str, UUID], datetime] = OrderedDict()

    def __len__(self) -> int:
        return len(self._until)

    def allow(self, user_id: str, transcript_id: UUID) -> None:
        """This user had a 200 or a 202 for this call just now."""
        now = self._clock()
        key = (user_id.casefold(), transcript_id)
        self._until.pop(key, None)
        self._until[key] = now + self._window
        self._drop_expired(now)
        while len(self._until) > self._max:
            self._until.popitem(last=False)

    def may_poll(self, user_id: str, transcript_id: UUID) -> bool:
        until = self._until.get((user_id.casefold(), transcript_id))
        return until is not None and self._clock() < until

    def _drop_expired(self, now: datetime) -> None:
        # Entries are kept in the order they were last allowed, so the oldest expire first.
        while self._until:
            key, until = next(iter(self._until.items()))
            if until > now:
                return
            del self._until[key]
