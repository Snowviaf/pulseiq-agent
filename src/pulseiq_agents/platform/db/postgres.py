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

from pulseiq_agents.platform.db.interface import RunRecord
from pulseiq_agents.platform.db.scripts import split_statements

_CONNECT_TIMEOUT_SECONDS = 10
_RUN = "nova_pulseiq.pulseiq_agents_run"
_JOURNAL = "nova_pulseiq.migration_journal_pulseiq_agents"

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


class PostgresRunStore:
    """:class:`~pulseiq_agents.platform.db.interface.RunStore` for Postgres."""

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
