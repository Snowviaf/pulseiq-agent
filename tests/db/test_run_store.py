"""Database tests against a real database, one run per dialect.

Each runs only when its environment variable holds a plain (not encrypted) connection string to a
TEST database, in the driver's own format:

* ``PULSEIQ_TEST_POSTGRES``  libpq string, a login allowed to create tables in schema nova_pulseiq
* ``PULSEIQ_TEST_MARIADB``   JSON object of PyMySQL arguments, same rights in database nova_pulseiq
* ``PULSEIQ_TEST_MSSQL``     ODBC string to a database where the DBA has ALREADY run the MSSQL
                             script. These tests never apply a script on MSSQL.

Otherwise they are skipped, and reported as "not run".

What they prove: the script applies (Postgres, MariaDB) and the TABLE has the columns (read from
information_schema, not from the journal); a run row round-trips with every value intact; the cost
total and the purge select by created_on correctly.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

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
from tests.db.columns import EXPECTED_TABLE_COLUMNS, NULLABLE, TEXT_WIDTHS

TEST_AGENT_CODE = "zz_db_test"  # rows written here carry this code and are deleted afterwards


def _env(name: str) -> str:
    return os.environ.get(name, "")


DIALECT_CASES = [
    pytest.param(
        "Postgres",
        "PULSEIQ_TEST_POSTGRES",
        marks=[
            pytest.mark.db_postgres,
            pytest.mark.skipif(
                not _env("PULSEIQ_TEST_POSTGRES"), reason="not run: PULSEIQ_TEST_POSTGRES not set"
            ),
        ],
    ),
    pytest.param(
        "MariaDb",
        "PULSEIQ_TEST_MARIADB",
        marks=[
            pytest.mark.db_mariadb,
            pytest.mark.skipif(
                not _env("PULSEIQ_TEST_MARIADB"), reason="not run: PULSEIQ_TEST_MARIADB not set"
            ),
        ],
    ),
    pytest.param(
        "MsSql",
        "PULSEIQ_TEST_MSSQL",
        marks=[
            pytest.mark.db_mssql,
            pytest.mark.skipif(
                not _env("PULSEIQ_TEST_MSSQL"),
                reason="not run: PULSEIQ_TEST_MSSQL not set (MSSQL tests held, expert reply Q19)",
            ),
        ],
    ),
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


def _record(created_on: datetime, cost: str = "0.012345") -> RunRecord:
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


def _far_past() -> datetime:
    # Old enough that no real row is affected by the purge test's cut-off.
    return datetime(2001, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(("db_type", "variable"), DIALECT_CASES)
def test_migration_and_table_shape(db_type: DbType, variable: str) -> None:
    connection = _env(variable)
    runner = _runner(db_type, connection)
    if runner is not None:
        run_migrations(db_type, runner)
        assert run_migrations(db_type, runner) == []  # idempotent
    store = _store(db_type, connection)
    check_database_at_start_up(store, db_type)  # journal holds every expected script

    columns = _table_columns(db_type, connection)

    assert set(columns) == set(EXPECTED_TABLE_COLUMNS[db_type])
    for column, data_type in EXPECTED_TABLE_COLUMNS[db_type].items():
        actual_type, width, nullable = columns[column]
        assert actual_type == data_type, (column, actual_type)
        if column in TEXT_WIDTHS:
            assert width == TEXT_WIDTHS[column], (column, width)
        assert nullable == (column in NULLABLE), (column, "nullable" if nullable else "not null")


@pytest.mark.parametrize(("db_type", "variable"), DIALECT_CASES)
def test_run_row_round_trip_cost_and_purge(db_type: DbType, variable: str) -> None:
    store = _store(db_type, _env(variable))
    ancient = _far_past()
    old = _record(ancient, cost="0.500000")
    recent = _record(ancient + timedelta(days=1), cost="0.250000")
    written: list[RunRecord] = [old, recent]
    try:
        for record in written:
            store.insert_run(record)

        read_back = store.get_run(recent.id)
        assert read_back == recent  # every value, including the non-ASCII correlation id

        assert store.cost_since(ancient) >= Decimal("0.750000")
        assert store.cost_since(ancient + timedelta(hours=12)) - store.cost_since(
            ancient + timedelta(days=2)
        ) == Decimal("0.250000")

        deleted = store.purge_batch(ancient + timedelta(hours=1), batch_size=1000)
        assert deleted >= 1
        assert store.get_run(old.id) is None
        assert store.get_run(recent.id) is not None
    finally:
        store.purge_batch(ancient + timedelta(days=2), batch_size=1000)


ConnectionFactory = Callable[[], Any]
