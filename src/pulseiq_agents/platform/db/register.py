"""The run register: the async face of :class:`RunStore`, and the start-up database check.

The database drivers block, so every call runs in a worker thread (``asyncio.to_thread``) and the
event loop stays free.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pulseiq_agents.platform.config import DbType
from pulseiq_agents.platform.db.interface import (
    DATABASE_NAME,
    ClaimResult,
    DatabaseStore,
    RunRecord,
    RunStore,
    SummaryClaim,
    SummaryOutcome,
    SummaryRecord,
    SummaryState,
    SummaryStore,
)
from pulseiq_agents.platform.db.mariadb import MariaDbRunStore
from pulseiq_agents.platform.db.mssql import MsSqlRunStore
from pulseiq_agents.platform.db.postgres import PostgresRunStore
from pulseiq_agents.platform.db.scripts import scripts_for
from pulseiq_agents.platform.errors import DatabaseStartupError

_log = logging.getLogger(__name__)


def open_store(db_type: DbType, connection_string: str) -> DatabaseStore:
    """The store for the configured dialect."""
    if db_type == "MsSql":
        return MsSqlRunStore(connection_string)
    if db_type == "Postgres":
        return PostgresRunStore(connection_string)
    return MariaDbRunStore(connection_string)


@dataclass(frozen=True)
class DatabaseHealth:
    reachable: bool
    latency_ms: int


class RunRegister:
    """Async access to ``pulseiq_agents_run``."""

    def __init__(self, store: RunStore, db_type: DbType) -> None:
        self._store = store
        self.db_type = db_type
        self.database_name = DATABASE_NAME

    async def insert(self, record: RunRecord) -> None:
        await asyncio.to_thread(self._store.insert_run, record)

    async def get(self, run_id: UUID) -> RunRecord | None:
        return await asyncio.to_thread(self._store.get_run, run_id)

    async def cost_since(self, since_utc: datetime) -> Decimal:
        return await asyncio.to_thread(self._store.cost_since, since_utc)

    def purge_batch_blocking(self, created_before_utc: datetime, batch_size: int) -> int:
        """Blocking on purpose: the purge runs on its own thread (see ``purge.py``)."""
        return self._store.purge_batch(created_before_utc, batch_size)

    async def health(self) -> DatabaseHealth:
        started = time.perf_counter()
        try:
            await asyncio.to_thread(self._store.ping)
        except Exception as error:  # noqa: BLE001 - any driver failure means "not reachable"
            _log.warning("Database not reachable", extra={"error_type": type(error).__name__})
            return DatabaseHealth(False, round((time.perf_counter() - started) * 1000))
        return DatabaseHealth(True, round((time.perf_counter() - started) * 1000))


class SummaryRegister:
    """Async access to ``pulseiq_agents_summary`` (M1-S1). Same threading rule as above."""

    def __init__(self, store: SummaryStore) -> None:
        self._store = store

    async def claim(self, claim: SummaryClaim) -> ClaimResult | None:
        return await asyncio.to_thread(self._store.claim_summary, claim)

    async def finish(
        self, tenant_id: str, transcript_id: UUID, expected_lock_ver: int, outcome: SummaryOutcome
    ) -> bool:
        return await asyncio.to_thread(
            self._store.finish_summary, tenant_id, transcript_id, expected_lock_ver, outcome
        )

    async def states(self, tenant_id: str, transcript_ids: list[UUID]) -> list[SummaryState]:
        return await asyncio.to_thread(self._store.summary_states, tenant_id, transcript_ids)

    async def get(self, tenant_id: str, transcript_id: UUID) -> SummaryRecord | None:
        return await asyncio.to_thread(self._store.get_summary, tenant_id, transcript_id)

    def purge_batch_blocking(self, updated_before_utc: datetime, batch_size: int) -> int:
        """Blocking on purpose: the purge runs on its own thread (see ``purge.py``)."""
        return self._store.purge_summary_batch(updated_before_utc, batch_size)


def check_database_at_start_up(store: RunStore, db_type: DbType) -> None:
    """Connect, and check that every migration script for the dialect is in the journal.

    Connecting also proves the connection string decrypted to something real: the Nova cipher has
    no integrity check, so a wrong key can produce garbage instead of an error.
    """
    try:
        store.ping()
        applied = store.applied_scripts()
    except Exception as error:
        raise DatabaseStartupError(
            f"Cannot use the {DATABASE_NAME} database ({db_type}): {type(error).__name__}: "
            f"{str(error)[:300]}. "
            "Check Database:ConnectionString, that the database is reachable, that the "
            "pulseiq_agents login can read migration_journal_pulseiq_agents, and that "
            "ENCRYPTION_KEY is right."
        ) from error
    missing = [
        script.journal_name for script in scripts_for(db_type) if script.journal_name not in applied
    ]
    if missing:
        hint = (
            "the DBA must run the MSSQL script"
            if db_type == "MsSql"
            else "run `pulseiq-agents migrate` with the admin connection string"
        )
        raise DatabaseStartupError(
            f"Migration script(s) not applied to {DATABASE_NAME}: {', '.join(missing)}; {hint}."
        )
