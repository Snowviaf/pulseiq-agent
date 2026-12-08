"""Postgres: every SQL statement for this service's tables, in schema ``nova_pulseiq``.

Driver: psycopg 3. The connection string is a libpq connection string, for example
``host=db port=5432 dbname=nova_pulseiq user=pulseiq_agents password=... sslmode=prefer``.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from pulseiq_agents.platform.db import summary_sql as q
from pulseiq_agents.platform.db.interface import (
    ClaimResult,
    RunRecord,
    SummaryClaim,
    SummaryOutcome,
    SummaryRecord,
    SummaryState,
)
from pulseiq_agents.platform.db.scripts import split_statements

_CONNECT_TIMEOUT_SECONDS = 10
_RUN = "nova_pulseiq.pulseiq_agents_run"
_JOURNAL = "nova_pulseiq.migration_journal_pulseiq_agents"
_SUMMARY = "nova_pulseiq.pulseiq_agents_summary"

_COLUMNS = tuple(RunRecord.model_fields)

_INSERT_RUN = (
    f"INSERT INTO {_RUN} ({', '.join(_COLUMNS)}) "  # noqa: S608 - column names are constants
    f"VALUES ({', '.join(['%s'] * len(_COLUMNS))})"
)
_SELECT_RUN = f"SELECT {', '.join(_COLUMNS)} FROM {_RUN} WHERE id = %s"  # noqa: S608 - constants
_COST_SINCE = f"SELECT COALESCE(SUM(model_cost_amount), 0) FROM {_RUN} WHERE created_on >= %s"  # noqa: S608
_PURGE_BATCH = (
    f"DELETE FROM {_RUN} WHERE id IN "  # noqa: S608 - constants
    f"(SELECT id FROM {_RUN} WHERE created_on < %s ORDER BY created_on LIMIT %s)"
)
_PURGE_BATCH_TAGGED = (
    f"DELETE FROM {_RUN} WHERE ai_agent_code = %s AND id IN "  # noqa: S608 - constants
    f"(SELECT id FROM {_RUN} WHERE created_on < %s AND ai_agent_code = %s "
    f"ORDER BY created_on LIMIT %s)"
)
_APPLIED_SCRIPTS = f"SELECT scriptname FROM {_JOURNAL}"  # noqa: S608 - constants
_CREATE_JOURNAL = f"""
CREATE TABLE IF NOT EXISTS {_JOURNAL}
(
    id          serial        NOT NULL,
    scriptname  varchar(255)  NOT NULL,
    applied     timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT pk_migration_journal_pulseiq_agents PRIMARY KEY (id)
)
"""
_INSERT_JOURNAL = f"INSERT INTO {_JOURNAL} (scriptname, applied) VALUES (%s, now())"  # noqa: S608


# --- pulseiq_agents_summary ---------------------------------------------------------------------

_CLAIM_INSERT = (
    f"INSERT INTO {_SUMMARY} ({', '.join(q.CLAIM_INSERT_COLUMNS)}, "  # noqa: S608 - constants
    "status_code, attempt_count, warning_count, lock_ver, frz_ind) "
    f"VALUES ({', '.join(['%s'] * len(q.CLAIM_INSERT_COLUMNS))}, 'summarising', 1, 0, 0, false) "
    "ON CONFLICT (tenant_id, transcript_id) DO NOTHING"
)
_TAKEOVER = (
    f"UPDATE {_SUMMARY} SET status_code = 'summarising', "  # noqa: S608 - constants
    + ", ".join(f"{c} = %s" for c in q.TAKEOVER_SET_COLUMNS)
    + ", attempt_count = attempt_count + 1, failure_class_code = NULL, "
    "failure_message_code = NULL, lock_ver = lock_ver + 1 "
    "WHERE tenant_id = %s AND transcript_id = %s AND frz_ind = false "
    "AND (status_code = 'failed' OR (status_code = 'summarising' AND claimed_on < %s)) "
    "RETURNING lock_ver, attempt_count"
)
_FINISH = (
    f"UPDATE {_SUMMARY} SET "  # noqa: S608 - constants
    + ", ".join(f"{c} = %s" for c in q.FINISH_SET_COLUMNS)
    + ", lock_ver = lock_ver + 1 "
    "WHERE tenant_id = %s AND transcript_id = %s AND lock_ver = %s "
    "AND status_code = 'summarising'"
)
_STATES = (
    f"SELECT {', '.join(q.STATE_COLUMNS)} FROM {_SUMMARY} "  # noqa: S608 - constants
    "WHERE tenant_id = %s AND transcript_id = ANY(%s)"
)
_GET_SUMMARY = (
    f"SELECT {', '.join(q.COLUMNS)} FROM {_SUMMARY} "  # noqa: S608 - constants
    "WHERE tenant_id = %s AND transcript_id = %s"
)
_PURGE_SUMMARY = (
    f"DELETE FROM {_SUMMARY} WHERE id IN "  # noqa: S608 - constants
    f"(SELECT id FROM {_SUMMARY} WHERE updated_on < %s ORDER BY updated_on LIMIT %s)"
)
_PURGE_SUMMARY_TAGGED = (
    f"DELETE FROM {_SUMMARY} WHERE tenant_id = %s AND id IN "  # noqa: S608 - constants
    f"(SELECT id FROM {_SUMMARY} WHERE updated_on < %s AND tenant_id = %s "
    "ORDER BY updated_on LIMIT %s)"
)


class PostgresRunStore:
    """:class:`~pulseiq_agents.platform.db.interface.RunStore` and
    :class:`~pulseiq_agents.platform.db.interface.SummaryStore` for Postgres."""

    def __init__(self, connection_string: str) -> None:
        self._connection_string = connection_string

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._connection_string, connect_timeout=_CONNECT_TIMEOUT_SECONDS)

    def ping(self) -> None:
        with self._connect() as connection:
            connection.execute("SELECT 1").fetchone()

    def applied_scripts(self) -> set[str]:
        with self._connect() as connection:
            return {row[0] for row in connection.execute(_APPLIED_SCRIPTS).fetchall()}

    def insert_run(self, record: RunRecord) -> None:
        values = [getattr(record, column) for column in _COLUMNS]
        with self._connect() as connection:  # commits on leaving the block
            connection.execute(_INSERT_RUN, values)

    def get_run(self, run_id: UUID) -> RunRecord | None:
        with self._connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(_SELECT_RUN, [run_id]).fetchone()
        return None if row is None else RunRecord.model_validate(row)

    def cost_since(self, since_utc: datetime) -> Decimal:
        with self._connect() as connection:
            row = connection.execute(_COST_SINCE, [since_utc]).fetchone()
        return Decimal(row[0]) if row is not None else Decimal(0)

    def purge_batch(
        self, created_before_utc: datetime, batch_size: int, ai_agent_code: str | None = None
    ) -> int:
        with self._connect() as connection:
            if ai_agent_code is None:
                return connection.execute(_PURGE_BATCH, [created_before_utc, batch_size]).rowcount
            parameters = [ai_agent_code, created_before_utc, ai_agent_code, batch_size]
            return connection.execute(_PURGE_BATCH_TAGGED, parameters).rowcount

    # --- pulseiq_agents_summary -----------------------------------------------------------------

    def claim_summary(self, claim: SummaryClaim) -> ClaimResult | None:
        with self._connect() as connection:  # one transaction: commits on leaving the block
            inserted = connection.execute(_CLAIM_INSERT, q.claim_insert_values(claim)).rowcount
            if inserted == 1:
                return ClaimResult(lock_ver=0, attempt_count=1)
            row = connection.execute(_TAKEOVER, q.takeover_values(claim)).fetchone()
        return None if row is None else ClaimResult(lock_ver=row[0], attempt_count=row[1])

    def finish_summary(
        self, tenant_id: str, transcript_id: UUID, expected_lock_ver: int, outcome: SummaryOutcome
    ) -> bool:
        values = q.finish_values(tenant_id, transcript_id, expected_lock_ver, outcome)
        with self._connect() as connection:
            return connection.execute(_FINISH, values).rowcount == 1

    def summary_states(self, tenant_id: str, transcript_ids: list[UUID]) -> list[SummaryState]:
        if not transcript_ids:
            return []
        with self._connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(_STATES, [tenant_id, transcript_ids]).fetchall()
        return [SummaryState.model_validate(row) for row in rows]

    def get_summary(self, tenant_id: str, transcript_id: UUID) -> SummaryRecord | None:
        with self._connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(_GET_SUMMARY, [tenant_id, transcript_id]).fetchone()
        return None if row is None else SummaryRecord.model_validate(row)

    def purge_summary_batch(
        self, updated_before_utc: datetime, batch_size: int, tenant_id: str | None = None
    ) -> int:
        with self._connect() as connection:
            if tenant_id is None:
                parameters: list[Any] = [updated_before_utc, batch_size]
                return connection.execute(_PURGE_SUMMARY, parameters).rowcount
            parameters = [tenant_id, updated_before_utc, tenant_id, batch_size]
            return connection.execute(_PURGE_SUMMARY_TAGGED, parameters).rowcount


class PostgresMigrationRunner:
    """:class:`~pulseiq_agents.platform.db.interface.MigrationRunner` for Postgres.

    Postgres runs DDL inside a transaction, so a script and its journal row commit together.
    """

    def __init__(self, admin_connection_string: str) -> None:
        self._connection_string = admin_connection_string

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._connection_string, connect_timeout=_CONNECT_TIMEOUT_SECONDS)

    def ensure_journal(self) -> None:
        with self._connect() as connection:
            connection.execute(_CREATE_JOURNAL)

    def applied_scripts(self) -> set[str]:
        with self._connect() as connection:
            return {row[0] for row in connection.execute(_APPLIED_SCRIPTS).fetchall()}

    def apply(self, script_name: str, sql: str) -> None:
        with self._connect() as connection:
            for statement in split_statements(sql):
                connection.execute(statement)
            connection.execute(_INSERT_JOURNAL, [script_name])
