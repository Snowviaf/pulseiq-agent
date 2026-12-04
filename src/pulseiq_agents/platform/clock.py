"""Time. All server times are UTC; the tenant's day comes from ``Tenant:TimeZoneId``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

Clock = Callable[[], datetime]
"""Returns the current time, timezone-aware UTC. Passed in so tests can set the time."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def start_of_tenant_day(now_utc: datetime, time_zone_id: str) -> datetime:
    """The UTC instant at which the tenant's current calendar day began.

    ``datetime-design.md`` lines 42-47: "today" is the tenant's day, never the UTC date.
    """
    zone = ZoneInfo(time_zone_id)
    local_midnight = datetime.combine(now_utc.astimezone(zone).date(), time.min, tzinfo=zone)
    return local_midnight.astimezone(UTC)
