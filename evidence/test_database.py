"""Database tests against a real database: evidence items ``postgres``, ``mariadb`` and ``mssql``.

Each item needs its environment variable to hold a plain (not encrypted) connection string to a
TEST database, in the driver's own format:

* ``PULSEIQ_TEST_POSTGRES``  libpq string, a login allowed to create tables in schema nova_pulseiq
* ``PULSEIQ_TEST_MARIADB``   JSON object of PyMySQL arguments, same rights in database nova_pulseiq
* ``PULSEIQ_TEST_MSSQL``     ODBC string to a database where the DBA has ALREADY run the MSSQL
                             script. These tests never apply a script on MSSQL.

Without it the test FAILS and names the variable (``evidence/conftest.py``); it never skips.

What they prove: the script applies (Postgres, MariaDB) and the TABLE has the columns, widths and
nullability (read from information_schema, not from the journal); a run row round-trips with every
value intact; the cost total and the purge select by created_on correctly.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from evidence.columns import EXPECTED_TABLE_COLUMNS, NULLABLE, TEXT_WIDTHS
from evidence.items import setting_for
from pulseiq_agents.platform.config import DbType
from pulseiq_agents.platform.db.interface import MigrationRunner, RunRecord, RunStore
from pulseiq_agents.platform.db.mariadb import (
    MariaDbMigrationRunner,
    MariaDbRunStore,
    connection_arguments,
)
from pulseiq_agents.platform.db.migrate import run_migrations
from pulseiq_agents.platform.db.mssql import MsSqlRunStore
from pulseiq_agents.platform.db.postgres import PostgresMigrationRunner, PostgresRunStore
from pulseiq_agents.platform.db.register import check_database_at_start_up
from pulseiq_agents.platform.ids import new_id

TEST_AGENT_CODE = "zz_db_test"  # rows written here carry this code and are deleted afterwards


DIALECT_CASES = [
    pytest.param("Postgres", "postgres", marks=pytest.mark.evidence("postgres"), id="postgres"),
    pytest.param("MariaDb", "mariadb", marks=pytest.mark.evidence("mariadb"), id="mariadb"),
    pytest.param("MsSql", "mssql", marks=pytest.mark.evidence("mssql"), id="mssql"),
]


def _store(db_type: DbType, connection: str) -> RunStore:
    if db_type == "Postgres":
        return PostgresRunStore(connection)
    if db_type == "MariaDb":
        return MariaDbRunStore(connection)
    return MsSqlRunStore(connection)


def _runner(db_type: DbType, connection: str) -> MigrationRunner | None:
    if db_type == "Postgres":
        return PostgresMigrationRunner(connection)
    if db_type == "MariaDb":
        return MariaDbMigrationRunner(connection)
    return None  # never on MSSQL


Column = tuple[str, int | None, bool]
"""Data type (lower case), character width (None if not text), nullable."""


def _table_columns(
    db_type: DbType, connection: str, table: str = "pulseiq_agents_run"
) -> dict[str, Column]:
    """Every column of a table as the database holds it, from information_schema."""
    assert table in ("pulseiq_agents_run", "pulseiq_agents_summary")  # constants only
    query = (
        "SELECT column_name, data_type, character_maximum_length, is_nullable "  # noqa: S608
        "FROM information_schema.columns "
        f"WHERE table_schema = %s AND table_name = '{table}'"
    )
    if db_type == "Postgres":
        import psycopg

        with psycopg.connect(connection) as conn:
            rows = conn.execute(query, ["nova_pulseiq"]).fetchall()
    elif db_type == "MariaDb":
        import pymysql

        with pymysql.connect(**connection_arguments(connection)) as conn, conn.cursor() as cursor:
            cursor.execute(query, ["nova_pulseiq"])
            rows = list(cursor.fetchall())
    else:
        import pyodbc

        with pyodbc.connect(connection) as conn:
            rows = (
                conn.cursor()
                .execute(
                    "SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE "  # noqa: S608
                    "FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS "
                    f"WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = '{table}'"
                )
                .fetchall()
            )
    return {
        str(name).lower(): (
            str(data_type).lower(),
            None if width is None else int(width),
            nullable == "YES",
        )
        for name, data_type, width, nullable in rows
    }


def _record(created_on: datetime, cost: str) -> RunRecord:
    """A test row, tagged zz_db_test.

    Expert rule: a test row may cost more than zero only if it is dated in 2001, where it can
    never move a real day's total; every row here is.
    """
    if created_on.year != 2001 and Decimal(cost) != 0:
        raise AssertionError("a test row with a cost must be dated in 2001")
    return RunRecord(
        id=new_id(),
        tenant_id="TEST",
        company_code="TEST",
        branch_code="TB",
        ai_agent_code=TEST_AGENT_CODE,
        ai_agent_version="1.0.0",
        prompt_version="v1",
        model_name="claude-opus-5-5",
        caller_code="api",
        status_code="succeeded",
        failure_class_code=None,
        input_token_count=21,
        output_token_count=3,
        model_cost_amount=Decimal(cost),
        model_cost_currency_code="USD",
        duration_ms=812,
        correlation_id="db-test-ÆØÅ",
        created_by="DBTEST",
        created_on=created_on,
        updated_by="DBTEST",
        updated_on=created_on,
        updated_at="203.0.113.42",
    )


# The cost window: two dates in 2001. cost_since(LOWER) - cost_since(UPPER) is the total of rows
# with LOWER <= created_on < UPPER. A real row (from 2026 on) is in both totals and cancels out.
LOWER = datetime(2001, 1, 1, 12, 0, 0, tzinfo=UTC)
UPPER = datetime(2001, 1, 3, 0, 0, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
# (created_on, cost, inside the window). Each cost has its own digit, so a wrongly counted row
# shows in the result.
COST_ROWS = [
    (LOWER - SECOND, "0.400000", False),  # just before the lower date
    (LOWER, "0.100000", True),  # exactly the lower date: counted
    (datetime(2001, 1, 2, tzinfo=UTC), "0.020000", True),
    (UPPER - SECOND, "0.003000", True),  # just before the upper date
    (UPPER, "5.000000", False),  # exactly the upper date: not counted
    (UPPER + SECOND, "0.700000", False),  # just after the upper date
]
EXPECTED_IN_WINDOW = Decimal("0.123000")


def _remove_test_rows(store: RunStore) -> None:
    """Delete every zz_db_test row, and only those: the delete carries the tag in its WHERE."""
    cutoff = datetime.now(UTC) + timedelta(days=1)
    while store.purge_batch(cutoff, batch_size=1000, ai_agent_code=TEST_AGENT_CODE):
        pass


def _require_service_login_on_mssql(db_type: DbType, store: RunStore) -> None:
    """On MSSQL the run must use the service's own login, so it also proves the grants."""
    if isinstance(store, MsSqlRunStore):
        login = store.login_name()
        if login.lower() != "pulseiq_agents":
            pytest.fail(
                f"The MSSQL evidence run must connect as pulseiq_agents, not {login!r}: "
                "set PULSEIQ_TEST_MSSQL with Uid=pulseiq_agents.",
                pytrace=False,
            )


@pytest.mark.parametrize(("db_type", "item"), DIALECT_CASES)
def test_migration_and_table_shape(db_type: DbType, item: str) -> None:
    connection = setting_for(item)
    store = _store(db_type, connection)
    _require_service_login_on_mssql(db_type, store)
    runner = _runner(db_type, connection)
    if runner is not None:
        run_migrations(db_type, runner)
        assert run_migrations(db_type, runner) == []  # idempotent
    check_database_at_start_up(store, db_type)  # journal holds every expected script

    columns = _table_columns(db_type, connection)

    assert set(columns) == set(EXPECTED_TABLE_COLUMNS[db_type])
    for column, data_type in EXPECTED_TABLE_COLUMNS[db_type].items():
        actual_type, width, nullable = columns[column]
        assert actual_type == data_type, (column, actual_type)
        if column in TEXT_WIDTHS:
            assert width == TEXT_WIDTHS[column], (column, width)
        assert nullable == (column in NULLABLE), (column, "nullable" if nullable else "not null")


@pytest.mark.parametrize(("db_type", "item"), DIALECT_CASES)
def test_run_row_round_trip_cost_sum_and_purge(
    db_type: DbType, item: str, record_property: Callable[[str, object], None]
) -> None:
    store = _store(db_type, setting_for(item))
    _require_service_login_on_mssql(db_type, store)
    _remove_test_rows(store)  # in case an earlier run died half-way
    rows = [(_record(when, cost), inside) for when, cost, inside in COST_ROWS]
    assert sum(r.model_cost_amount for r, inside in rows if inside) == EXPECTED_IN_WINDOW
    try:
        for row, _inside in rows:
            store.insert_run(row)

        middle = rows[2][0]
        assert store.get_run(middle.id) == middle  # every value, the non-ASCII correlation id too

        # The sum and both boundaries, proved on this database. Real rows cancel out.
        in_window = store.cost_since(LOWER) - store.cost_since(UPPER)
        assert in_window == EXPECTED_IN_WINDOW, f"cost window total {in_window}, expected 0.123000"
        record_property("evidence_note", "cost sum and boundaries proved on a real database")

        # The purge deletes rows strictly older than its cut-off, and only tagged ones.
        before_lower, at_lower = rows[0][0], rows[1][0]
        deleted = store.purge_batch(LOWER, 1000, ai_agent_code=TEST_AGENT_CODE)
        assert deleted == 1
        assert store.get_run(before_lower.id) is None
        assert store.get_run(at_lower.id) is not None
    finally:
        _remove_test_rows(store)
    assert all(store.get_run(row.id) is None for row, _inside in rows)
