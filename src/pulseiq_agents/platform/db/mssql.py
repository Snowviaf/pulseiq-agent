"""MSSQL: every SQL statement for this service's tables, in ``nova_pulseiq.dbo``.

Driver: pyodbc with Microsoft ODBC Driver 18 for SQL Server. The connection string is an ODBC
connection string, for example::

    Driver={ODBC Driver 18 for SQL Server};Server=localhost;Database=nova_pulseiq;
    Uid=pulseiq_agents;Pwd=...;Encrypt=yes;TrustServerCertificate=yes

Every string parameter is bound explicitly as ``nvarchar`` of the column's width
(``cursor.setinputsizes``), so SQL Server compares like with like and keeps its index seek.

There is no migration runner for MSSQL on purpose: no script, agent or deploy step applies a script
on MSSQL. The DBA runs ``migrations/mssql/V001__create_pulseiq_agents_run.sql``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pyodbc

from pulseiq_agents.platform.db.interface import RunRecord

_LOGIN_TIMEOUT_SECONDS = 10
_RUN = "nova_pulseiq.dbo.pulseiq_agents_run"
_JOURNAL = "nova_pulseiq.dbo.migration_journal_pulseiq_agents"
_COLUMNS = tuple(RunRecord.model_fields)

# nvarchar widths, as in the V001 script. A column missing here is not text.
_NVARCHAR_WIDTH = {
    "tenant_id": 10,
    "company_code": 10,
    "branch_code": 10,
    "ai_agent_code": 50,
    "ai_agent_version": 20,
    "prompt_version": 20,
    "model_name": 100,
    "caller_code": 10,
    "status_code": 20,
    "failure_class_code": 20,
    "model_cost_currency_code": 3,
    "correlation_id": 100,
    "created_by": 10,
    "updated_by": 10,
    "updated_at": 50,
}
_ID_TEXT_WIDTH = 36
_DATETIME2_SIZE, _DATETIME2_SCALE = 27, 7

_INSERT_RUN = (
    f"INSERT INTO {_RUN} ({', '.join(_COLUMNS)}) "  # noqa: S608 - column names are constants
    "VALUES (CONVERT(uniqueidentifier, ?), " + ", ".join(["?"] * (len(_COLUMNS) - 1)) + ")"
)
_SELECT_RUN = (
    f"SELECT CONVERT(nvarchar(36), id) AS id, {', '.join(_COLUMNS[1:])} "  # noqa: S608 - constants
    f"FROM {_RUN} WHERE id = CONVERT(uniqueidentifier, ?)"
)
_COST_SINCE = f"SELECT COALESCE(SUM(model_cost_amount), 0) FROM {_RUN} WHERE created_on >= ?"  # noqa: S608
_PURGE_BATCH = f"DELETE TOP (?) FROM {_RUN} WHERE created_on < ?"
_PURGE_BATCH_TAGGED = f"DELETE TOP (?) FROM {_RUN} WHERE created_on < ? AND ai_agent_code = ?"
_APPLIED_SCRIPTS = f"SELECT [ScriptName] FROM {_JOURNAL}"  # noqa: S608 - constants


def _input_size(column: str, value: Any) -> tuple[int, int, int]:
    """The ODBC type, size and scale to bind ``value`` for ``column`` with."""
    if column == "id":
        return (pyodbc.SQL_WVARCHAR, _ID_TEXT_WIDTH, 0)
    if column in _NVARCHAR_WIDTH:
        return (pyodbc.SQL_WVARCHAR, _NVARCHAR_WIDTH[column], 0)
    if isinstance(value, bool):
        return (pyodbc.SQL_BIT, 1, 0)
    if isinstance(value, int):
        return (pyodbc.SQL_INTEGER, 0, 0)
    if isinstance(value, Decimal):
        return (pyodbc.SQL_DECIMAL, 18, 6)
    if isinstance(value, datetime):
        return (pyodbc.SQL_TYPE_TIMESTAMP, _DATETIME2_SIZE, _DATETIME2_SCALE)
    raise TypeError(f"no MSSQL parameter type for column {column}")


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


class MsSqlRunStore:
    """:class:`~pulseiq_agents.platform.db.interface.RunStore` for MSSQL."""

    def __init__(self, connection_string: str) -> None:
        self._connection_string = connection_string

    def _connect(self) -> Any:
        return pyodbc.connect(self._connection_string, timeout=_LOGIN_TIMEOUT_SECONDS)

    def ping(self) -> None:
        with self._connect() as connection:
            connection.cursor().execute("SELECT 1").fetchone()

    def applied_scripts(self) -> set[str]:
        with self._connect() as connection:
            return {row[0] for row in connection.cursor().execute(_APPLIED_SCRIPTS).fetchall()}

    def insert_run(self, record: RunRecord) -> None:
        values: list[Any] = []
        for column in _COLUMNS:
            value = getattr(record, column)
            if column == "id":
                value = str(value)
            elif isinstance(value, datetime):
                value = _utc_naive(value)
            values.append(value)
        sizes = [_input_size(column, value) for column, value in zip(_COLUMNS, values, strict=True)]
        with self._connect() as connection:  # pyodbc commits on leaving the block
            cursor = connection.cursor()
            cursor.setinputsizes(sizes)
            cursor.execute(_INSERT_RUN, values)

    def get_run(self, run_id: UUID) -> RunRecord | None:
        with self._connect() as connection:
            cursor = connection.cursor()
            cursor.setinputsizes([(pyodbc.SQL_WVARCHAR, _ID_TEXT_WIDTH, 0)])
            row = cursor.execute(_SELECT_RUN, [str(run_id)]).fetchone()
            if row is None:
                return None
            names = [description[0] for description in cursor.description]
        values = dict(zip(names, row, strict=True))
        for column in ("created_on", "updated_on"):
            values[column] = values[column].replace(tzinfo=UTC)
        return RunRecord.model_validate(values)

    def cost_since(self, since_utc: datetime) -> Decimal:
        with self._connect() as connection:
            cursor = connection.cursor()
            cursor.setinputsizes([(pyodbc.SQL_TYPE_TIMESTAMP, _DATETIME2_SIZE, _DATETIME2_SCALE)])
            row = cursor.execute(_COST_SINCE, [_utc_naive(since_utc)]).fetchone()
        return Decimal(row[0]) if row is not None else Decimal(0)

    def purge_batch(
        self, created_before_utc: datetime, batch_size: int, ai_agent_code: str | None = None
    ) -> int:
        sizes = [
            (pyodbc.SQL_INTEGER, 0, 0),
            (pyodbc.SQL_TYPE_TIMESTAMP, _DATETIME2_SIZE, _DATETIME2_SCALE),
        ]
        parameters: list[Any] = [batch_size, _utc_naive(created_before_utc)]
        statement = _PURGE_BATCH
        if ai_agent_code is not None:
            sizes.append((pyodbc.SQL_WVARCHAR, _NVARCHAR_WIDTH["ai_agent_code"], 0))
            parameters.append(ai_agent_code)
            statement = _PURGE_BATCH_TAGGED
        with self._connect() as connection:
            cursor = connection.cursor()
            cursor.setinputsizes(sizes)
            cursor.execute(statement, parameters)
            return int(cursor.rowcount)

    def login_name(self) -> str:
        """The login this connection runs as (the evidence run checks it is pulseiq_agents)."""
        with self._connect() as connection:
            return str(connection.cursor().execute("SELECT SUSER_SNAME()").fetchone()[0])
