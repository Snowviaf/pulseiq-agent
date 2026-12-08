"""MariaDB: every SQL statement for this service's tables, in database ``nova_pulseiq``.

Driver: PyMySQL (pure Python, so no C client library on the server). PyMySQL has no connection
string of its own; it takes keyword arguments. The connection string is therefore a JSON object of
those arguments, for example::

    {"host": "db", "port": 3306, "user": "pulseiq_agents", "password": "...",
     "database": "nova_pulseiq"}

Allowed keys: host, port, user, password, database, connect_timeout, ssl_ca, ssl_verify_cert.

MariaDB has no time-zone-aware column type: ``DATETIME(6)`` holds UTC by convention
(``datetime-design.md``), so UTC is written without a zone and read back as UTC.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pymysql
import pymysql.cursors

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

_ALLOWED_KEYS = frozenset(
    {"host", "port", "user", "password", "database", "connect_timeout", "ssl_ca", "ssl_verify_cert"}
)
_RUN = "`nova_pulseiq`.`pulseiq_agents_run`"
_JOURNAL = "`nova_pulseiq`.`migration_journal_pulseiq_agents`"
_SUMMARY = "`nova_pulseiq`.`pulseiq_agents_summary`"
_DUPLICATE_KEY = 1062
_COLUMNS = tuple(RunRecord.model_fields)
_TIMESTAMP_COLUMNS = ("created_on", "updated_on")

_INSERT_RUN = (
    f"INSERT INTO {_RUN} ({', '.join(f'`{c}`' for c in _COLUMNS)}) "  # noqa: S608 - constants
    f"VALUES ({', '.join(['%s'] * len(_COLUMNS))})"
)
_SELECT_RUN = f"SELECT {', '.join(f'`{c}`' for c in _COLUMNS)} FROM {_RUN} WHERE `id` = %s"  # noqa: S608
_COST_SINCE = f"SELECT COALESCE(SUM(`model_cost_amount`), 0) FROM {_RUN} WHERE `created_on` >= %s"  # noqa: S608
_PURGE_BATCH = f"DELETE FROM {_RUN} WHERE `created_on` < %s ORDER BY `created_on` LIMIT %s"  # noqa: S608
_PURGE_BATCH_TAGGED = (
    f"DELETE FROM {_RUN} WHERE `created_on` < %s AND `ai_agent_code` = %s "  # noqa: S608
    "ORDER BY `created_on` LIMIT %s"
)
_APPLIED_SCRIPTS = f"SELECT `scriptname` FROM {_JOURNAL}"  # noqa: S608 - constants
_CREATE_JOURNAL = f"""
CREATE TABLE IF NOT EXISTS {_JOURNAL}
(
    `id`          INT           NOT NULL AUTO_INCREMENT,
    `scriptname`  VARCHAR(255)  NOT NULL,
    `applied`     DATETIME(6)   NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB
"""
_INSERT_JOURNAL = f"INSERT INTO {_JOURNAL} (`scriptname`, `applied`) VALUES (%s, UTC_TIMESTAMP(6))"  # noqa: S608


# --- pulseiq_agents_summary ---------------------------------------------------------------------

_CLAIM_INSERT = (
    f"INSERT INTO {_SUMMARY} ({', '.join(f'`{c}`' for c in q.CLAIM_INSERT_COLUMNS)}, "  # noqa: S608
    "`status_code`, `attempt_count`, `warning_count`, `lock_ver`, `frz_ind`) "
    f"VALUES ({', '.join(['%s'] * len(q.CLAIM_INSERT_COLUMNS))}, 'summarising', 1, 0, 0, 0)"
)
_TAKEOVER = (
    f"UPDATE {_SUMMARY} SET `status_code` = 'summarising', "  # noqa: S608 - constants
    + ", ".join(f"`{c}` = %s" for c in q.TAKEOVER_SET_COLUMNS)
    + ", `attempt_count` = `attempt_count` + 1, `failure_class_code` = NULL, "
    "`failure_message_code` = NULL, `lock_ver` = `lock_ver` + 1 "
    "WHERE `tenant_id` = %s AND `transcript_id` = %s AND `frz_ind` = 0 "
    "AND (`status_code` = 'failed' OR (`status_code` = 'summarising' AND `claimed_on` < %s))"
)
_CLAIMED = (
    f"SELECT `lock_ver`, `attempt_count` FROM {_SUMMARY} "  # noqa: S608 - constants
    "WHERE `tenant_id` = %s AND `transcript_id` = %s"
)
_FINISH = (
    f"UPDATE {_SUMMARY} SET "  # noqa: S608 - constants
    + ", ".join(f"`{c}` = %s" for c in q.FINISH_SET_COLUMNS)
    + ", `lock_ver` = `lock_ver` + 1 "
    "WHERE `tenant_id` = %s AND `transcript_id` = %s AND `lock_ver` = %s "
    "AND `status_code` = 'summarising'"
)
_STATES = (
    f"SELECT {', '.join(f'`{c}`' for c in q.STATE_COLUMNS)} FROM {_SUMMARY} "  # noqa: S608
    "WHERE `tenant_id` = %s AND `transcript_id` IN ({ids})"
)
_GET_SUMMARY = (
    f"SELECT {', '.join(f'`{c}`' for c in q.COLUMNS)} FROM {_SUMMARY} "  # noqa: S608
    "WHERE `tenant_id` = %s AND `transcript_id` = %s"
)
_PURGE_SUMMARY = f"DELETE FROM {_SUMMARY} WHERE `updated_on` < %s ORDER BY `updated_on` LIMIT %s"  # noqa: S608
_PURGE_SUMMARY_TAGGED = (
    f"DELETE FROM {_SUMMARY} WHERE `updated_on` < %s AND `tenant_id` = %s "  # noqa: S608
    "ORDER BY `updated_on` LIMIT %s"
)


def _bind(value: Any) -> Any:
    """A value as PyMySQL takes it: UUIDs as text, timestamps as naive UTC."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return _utc_naive(value)
    return value


def _read_summary_row(row: dict[str, Any]) -> dict[str, Any]:
    for column in q.TIMESTAMP_COLUMNS:
        if row.get(column) is not None:
            row[column] = row[column].replace(tzinfo=UTC)
    if "frz_ind" in row:
        row["frz_ind"] = bool(row["frz_ind"])
    return row


def connection_arguments(connection_string: str) -> dict[str, Any]:
    """The PyMySQL keyword arguments from the JSON connection string."""
    try:
        arguments = json.loads(connection_string)
    except json.JSONDecodeError as error:
        raise ValueError("the MariaDB connection string must be a JSON object") from error
    if not isinstance(arguments, dict):
        raise ValueError("the MariaDB connection string must be a JSON object")  # noqa: TRY004
    unknown = set(arguments) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(f"the MariaDB connection string has unknown keys: {sorted(unknown)}")
    return {"connect_timeout": 10, "charset": "utf8mb4", **arguments}


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


class MariaDbRunStore:
    """:class:`~pulseiq_agents.platform.db.interface.RunStore` and
    :class:`~pulseiq_agents.platform.db.interface.SummaryStore` for MariaDB."""

    def __init__(self, connection_string: str) -> None:
        self._arguments = connection_arguments(connection_string)

    def _connect(self) -> pymysql.connections.Connection[Any]:
        return pymysql.connect(**self._arguments)

    def ping(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()

    def applied_scripts(self) -> set[str]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(_APPLIED_SCRIPTS)
            return {row[0] for row in cursor.fetchall()}

    def insert_run(self, record: RunRecord) -> None:
        values: list[Any] = []
        for column in _COLUMNS:
            value = getattr(record, column)
            if column == "id":
                value = str(value)
            elif column in _TIMESTAMP_COLUMNS:
                value = _utc_naive(value)
            values.append(value)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(_INSERT_RUN, values)
            connection.commit()

    def get_run(self, run_id: UUID) -> RunRecord | None:
        with self._connect() as connection, connection.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(_SELECT_RUN, [str(run_id)])
            row = cursor.fetchone()
        if row is None:
            return None
        for column in _TIMESTAMP_COLUMNS:
            row[column] = row[column].replace(tzinfo=UTC)
        return RunRecord.model_validate(row)

    def cost_since(self, since_utc: datetime) -> Decimal:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(_COST_SINCE, [_utc_naive(since_utc)])
            row = cursor.fetchone()
        return Decimal(row[0]) if row is not None else Decimal(0)

    def purge_batch(
        self, created_before_utc: datetime, batch_size: int, ai_agent_code: str | None = None
    ) -> int:
        cutoff = _utc_naive(created_before_utc)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                if ai_agent_code is None:
                    deleted = cursor.execute(_PURGE_BATCH, [cutoff, batch_size])
                else:
                    parameters = [cutoff, ai_agent_code, batch_size]
                    deleted = cursor.execute(_PURGE_BATCH_TAGGED, parameters)
            connection.commit()
        return int(deleted)

    # --- pulseiq_agents_summary -----------------------------------------------------------------

    def claim_summary(self, claim: SummaryClaim) -> ClaimResult | None:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                try:
                    cursor.execute(_CLAIM_INSERT, [_bind(v) for v in q.claim_insert_values(claim)])
                except pymysql.err.IntegrityError as error:
                    if error.args[0] != _DUPLICATE_KEY:
                        raise
                    # A failed duplicate insert leaves InnoDB holding a shared lock on the key;
                    # two racers then deadlock on the UPDATE. End that transaction first.
                    connection.rollback()
                else:
                    connection.commit()
                    return ClaimResult(lock_ver=0, attempt_count=1)
                taken = cursor.execute(_TAKEOVER, [_bind(v) for v in q.takeover_values(claim)])
                row = None
                if taken == 1:  # the row stays locked by this transaction until the commit
                    cursor.execute(_CLAIMED, [claim.tenant_id, str(claim.transcript_id)])
                    row = cursor.fetchone()
            connection.commit()
        return None if row is None else ClaimResult(lock_ver=row[0], attempt_count=row[1])

    def finish_summary(
        self, tenant_id: str, transcript_id: UUID, expected_lock_ver: int, outcome: SummaryOutcome
    ) -> bool:
        values = q.finish_values(tenant_id, transcript_id, expected_lock_ver, outcome)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                changed = cursor.execute(_FINISH, [_bind(v) for v in values])
            connection.commit()
        return int(changed) == 1

    def summary_states(self, tenant_id: str, transcript_ids: list[UUID]) -> list[SummaryState]:
        states: list[SummaryState] = []
        with self._connect() as connection, connection.cursor(pymysql.cursors.DictCursor) as cursor:
            for chunk in q.chunks(transcript_ids):
                cursor.execute(
                    _STATES.format(ids=", ".join(["%s"] * len(chunk))),
                    [tenant_id, *(str(i) for i in chunk)],
                )
                states.extend(
                    SummaryState.model_validate(_read_summary_row(row)) for row in cursor.fetchall()
                )
        return states

    def get_summary(self, tenant_id: str, transcript_id: UUID) -> SummaryRecord | None:
        with self._connect() as connection, connection.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(_GET_SUMMARY, [tenant_id, str(transcript_id)])
            row = cursor.fetchone()
        return None if row is None else SummaryRecord.model_validate(_read_summary_row(row))

    def purge_summary_batch(
        self, updated_before_utc: datetime, batch_size: int, tenant_id: str | None = None
    ) -> int:
        cutoff = _utc_naive(updated_before_utc)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                if tenant_id is None:
                    deleted = cursor.execute(_PURGE_SUMMARY, [cutoff, batch_size])
                else:
                    deleted = cursor.execute(_PURGE_SUMMARY_TAGGED, [cutoff, tenant_id, batch_size])
            connection.commit()
        return int(deleted)


class MariaDbMigrationRunner:
    """:class:`~pulseiq_agents.platform.db.interface.MigrationRunner` for MariaDB.

    MariaDB commits DDL statements on its own, so a script and its journal row cannot be one
    transaction. Our scripts use ``IF NOT EXISTS`` throughout, so a script interrupted before its
    journal row is written can simply be run again.
    """

    def __init__(self, admin_connection_string: str) -> None:
        self._arguments = connection_arguments(admin_connection_string)

    def _connect(self) -> pymysql.connections.Connection[Any]:
        return pymysql.connect(**self._arguments)

    def ensure_journal(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(_CREATE_JOURNAL)

    def applied_scripts(self) -> set[str]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(_APPLIED_SCRIPTS)
            return {row[0] for row in cursor.fetchall()}

    def apply(self, script_name: str, sql: str) -> None:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                for statement in split_statements(sql):
                    cursor.execute(statement)
                cursor.execute(_INSERT_JOURNAL, [script_name])
            connection.commit()
