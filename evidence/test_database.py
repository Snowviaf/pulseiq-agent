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


def _table_columns(db_type: DbType, connection: str) -> dict[str, Column]:
    """Every column of pulseiq_agents_run as the database holds it, from information_schema."""
    query = (
        "SELECT column_name, data_type, character_maximum_length, is_nullable "
        "FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = 'pulseiq_agents_run'"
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
                    "SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE "
                    "FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'pulseiq_agents_run'"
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


def _record(created_on: datetime) -> RunRecord:
    """A test row: tagged zz_db_test, cost zero, so it can never move a day's cost total."""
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
        model_cost_amount=Decimal(0),
        model_cost_currency_code="USD",
        duration_ms=812,
        correlation_id="db-test-ÆØÅ",
        created_by="DBTEST",
        created_on=created_on,
        updated_by="DBTEST",
        updated_on=created_on,
        updated_at="203.0.113.42",
    )


def _far_past() -> datetime:
    """Test rows are dated here: older than any real row, so no real row shares their window."""
    return datetime(2001, 1, 1, tzinfo=UTC)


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
def test_run_row_round_trip_cost_and_purge(db_type: DbType, item: str) -> None:
    store = _store(db_type, setting_for(item))
    _require_service_login_on_mssql(db_type, store)
    _remove_test_rows(store)  # in case an earlier run died half-way
    ancient = _far_past()
    old = _record(ancient)
    recent = _record(ancient + timedelta(days=1))
    try:
        store.insert_run(old)
        store.insert_run(recent)

        assert store.get_run(recent.id) == recent  # every value, the non-ASCII correlation id too

        # Test rows cost zero (expert condition), so the window's total is unchanged by them.
        in_window = store.cost_since(ancient + timedelta(hours=12)) - store.cost_since(
            ancient + timedelta(days=2)
        )
        assert in_window == Decimal(0)

        deleted = store.purge_batch(
            ancient + timedelta(hours=1), 1000, ai_agent_code=TEST_AGENT_CODE
        )
        assert deleted == 1
        assert store.get_run(old.id) is None
        assert store.get_run(recent.id) is not None
    finally:
        _remove_test_rows(store)
    assert store.get_run(recent.id) is None
