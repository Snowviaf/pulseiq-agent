"""Database layer without a database: scripts, start-up check, migrate rules, /health/db."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.db.mariadb import connection_arguments
from pulseiq_agents.platform.db.migrate import migration_runner, run_migrations
from pulseiq_agents.platform.db.register import check_database_at_start_up
from pulseiq_agents.platform.db.scripts import scripts_for, split_statements
from pulseiq_agents.platform.errors import ConfigurationError, DatabaseStartupError
from tests.fakes import InMemoryMigrationRunner, InMemoryRunStore
from tests.support import make_services

DIALECTS = ("MsSql", "Postgres", "MariaDb")
EXPECTED_COLUMNS = [
    "id", "tenant_id", "company_code", "branch_code", "ai_agent_code", "ai_agent_version",
    "prompt_version", "model_name", "caller_code", "status_code", "failure_class_code",
    "input_token_count", "output_token_count", "model_cost_amount", "model_cost_currency_code",
    "duration_ms", "correlation_id", "lock_ver", "frz_ind", "created_by", "created_on",
    "updated_by", "updated_on", "updated_at",
]  # fmt: skip
EXPECTED_SUMMARY_COLUMNS = [
    "id", "tenant_id", "company_code", "branch_code", "transcript_id", "status_code",
    "claimed_on", "caller_code", "attempt_count", "summary_json", "headline", "warning_count",
    "content_hash", "failure_class_code", "failure_message_code", "ai_agent_version",
    "prompt_version", "model_name", "summarised_on", "run_id", "lock_ver", "frz_ind",
    "created_by", "created_on", "updated_by", "updated_on", "updated_at",
]  # fmt: skip
SCRIPT_CASES = [
    pytest.param(db_type, index, id=f"{db_type}-V00{index + 1}")
    for db_type in DIALECTS
    for index in (0, 1)
]


@pytest.mark.parametrize("db_type", DIALECTS)
def test_each_dialect_has_v001_and_v002_with_every_column(db_type: str) -> None:
    scripts = scripts_for(db_type)  # type: ignore[arg-type]

    assert [s.journal_name.rsplit(".", 2)[-2] for s in scripts] == [
        "V001__create_pulseiq_agents_run",
        "V002__create_pulseiq_agents_summary",
    ]
    for script, columns in zip(scripts, (EXPECTED_COLUMNS, EXPECTED_SUMMARY_COLUMNS), strict=True):
        for column in columns:
            assert re.search(rf"[`\s]{column}[`\s]", script.sql), f"{db_type}: {column} missing"


@pytest.mark.parametrize("db_type", DIALECTS)
def test_the_summary_table_is_unique_on_tenant_and_transcript_only(db_type: str) -> None:
    sql = scripts_for(db_type)[1].sql  # type: ignore[arg-type]

    unique = re.findall(r"UNIQUE \(([^)]*)\)", sql)
    assert [u.replace("`", "").replace(" ", "") for u in unique] == ["tenant_id,transcript_id"]


@pytest.mark.parametrize(("db_type", "index"), SCRIPT_CASES)
def test_every_table_reference_names_its_database_or_schema(db_type: str, index: int) -> None:
    sql = scripts_for(db_type)[index].sql  # type: ignore[arg-type]
    references = re.findall(r"(?:TABLE(?: IF NOT EXISTS)?|ON|INTO)\s+([`\w.]+)", sql)

    assert references
    for reference in references:
        if reference.upper() in {"NOVA_PULSEIQ.SYS.INDEXES"}:
            continue
        assert reference.replace("`", "").startswith("nova_pulseiq."), reference


@pytest.mark.parametrize("index", [0, 1])
def test_mssql_script_text_columns_are_all_nvarchar(index: int) -> None:
    lines = scripts_for("MsSql")[index].sql.splitlines()
    sql = "\n".join(line for line in lines if not line.strip().startswith("--"))

    assert not re.search(r"\s(?<!n)varchar\(", sql)
    assert "char(36)" not in sql.lower()
    assert not re.search(r"\s(n?text|ntext)\s", sql.lower())  # nvarchar(max), never text


@pytest.mark.parametrize(("db_type", "index"), SCRIPT_CASES)
def test_constraint_and_index_names_are_under_63_characters(db_type: str, index: int) -> None:
    sql = scripts_for(db_type)[index].sql  # type: ignore[arg-type]
    names = re.findall(r"(?:CONSTRAINT|INDEX)\s+`?(\w+)`?", sql)

    assert names
    assert all(len(name) < 63 for name in names), names


@pytest.mark.parametrize(
    ("index", "name"),
    [(0, "V001__create_pulseiq_agents_run"), (1, "V002__create_pulseiq_agents_summary")],
)
def test_mssql_script_writes_its_own_journal_row_with_the_expected_name(
    index: int, name: str
) -> None:
    script = scripts_for("MsSql")[index]

    assert script.journal_name == f"pulseiq_agents.migrations.mssql.{name}.sql"
    assert f"N'{script.journal_name}'" in script.sql


def test_split_statements() -> None:
    sql = "-- comment\nCREATE TABLE a\n(\n  x int\n);\n\n-- another\nCREATE INDEX i ON a (x);\n"

    assert split_statements(sql) == ["CREATE TABLE a\n(\n  x int\n)", "CREATE INDEX i ON a (x)"]


def test_split_statements_refuses_an_unterminated_script() -> None:
    with pytest.raises(ValueError, match="does not end"):
        split_statements("CREATE TABLE a (x int)")


@pytest.mark.parametrize("db_type", ["Postgres", "MariaDb"])
@pytest.mark.parametrize("index", [0, 1])
def test_shipped_scripts_split_cleanly(db_type: str, index: int) -> None:
    statements = split_statements(scripts_for(db_type)[index].sql)  # type: ignore[arg-type]

    assert statements[0].startswith("CREATE TABLE IF NOT EXISTS")


# --- start-up check -----------------------------------------------------------------------------


def test_start_up_check_passes_when_every_script_is_journalled() -> None:
    store = InMemoryRunStore(applied={s.journal_name for s in scripts_for("Postgres")})

    check_database_at_start_up(store, "Postgres")


def test_start_up_refuses_when_a_script_is_missing_from_the_journal() -> None:
    with pytest.raises(DatabaseStartupError, match="pulseiq-agents migrate"):
        check_database_at_start_up(InMemoryRunStore(), "Postgres")


def test_start_up_on_mssql_points_at_the_dba() -> None:
    with pytest.raises(DatabaseStartupError, match="DBA must run the MSSQL script"):
        check_database_at_start_up(InMemoryRunStore(), "MsSql")


def test_start_up_refuses_when_the_database_is_unreachable() -> None:
    with pytest.raises(DatabaseStartupError, match="ENCRYPTION_KEY is right"):
        check_database_at_start_up(InMemoryRunStore(reachable=False), "Postgres")


# --- migrate ------------------------------------------------------------------------------------


def test_migrate_refuses_on_mssql_whatever_the_environment() -> None:
    with pytest.raises(ConfigurationError, match="never runs on MSSQL"):
        migration_runner(
            "MsSql", {"PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING": "x", "ENCRYPTION_KEY": "k"}
        )


def test_migrate_needs_the_admin_connection_string() -> None:
    with pytest.raises(ConfigurationError, match="PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING"):
        migration_runner("Postgres", {"ENCRYPTION_KEY": "k"})


def test_migrate_applies_only_what_is_missing() -> None:
    runner = InMemoryMigrationRunner()

    first = run_migrations("Postgres", runner)
    second = run_migrations("Postgres", runner)

    assert runner.journal_created
    assert first == [
        "pulseiq_agents.migrations.postgres.V001__create_pulseiq_agents_run.sql",
        "pulseiq_agents.migrations.postgres.V002__create_pulseiq_agents_summary.sql",
    ]
    assert second == []


def test_mariadb_connection_string_is_a_json_object_of_known_keys() -> None:
    assert connection_arguments('{"host": "db", "user": "u", "password": "p"}')["host"] == "db"
    with pytest.raises(ValueError, match="JSON object"):
        connection_arguments("Server=db;Uid=u")
    with pytest.raises(ValueError, match="unknown keys"):
        connection_arguments('{"host": "db", "init_command": "DROP TABLE x"}')


# --- /health/db ---------------------------------------------------------------------------------


@pytest.fixture
def store() -> InMemoryRunStore:
    return InMemoryRunStore()


@pytest.fixture
def client(settings: Settings, store: InMemoryRunStore) -> Iterator[TestClient]:
    with TestClient(create_app(make_services(settings, store=store))) as test_client:
        yield test_client


def test_health_db_names_the_store_as_reachable(client: TestClient) -> None:
    response = client.get("/health/db")

    assert response.status_code == 200
    body = response.json()
    assert body["database"] == "nova_pulseiq"
    assert body["reachable"] is True
    assert body["status"] == "healthy"
    assert body["db_type"] == "Postgres"


def test_health_db_is_503_when_unreachable_without_the_driver_message(
    client: TestClient, store: InMemoryRunStore
) -> None:
    store.reachable = False

    response = client.get("/health/db")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == "urn:nova:pulseiq-agents:database-unreachable"
    assert (body["status"], body["database"], body["reachable"]) == (503, "nova_pulseiq", False)
    assert body["correlation_id"]
    assert "database down" not in response.text


def test_the_tag_scoped_purge_names_the_tag_in_the_where_clause_on_every_dialect() -> None:
    """The evidence run deletes only through this statement (expert condition, Q19)."""
    from pulseiq_agents.platform.db import mariadb, mssql, postgres

    for module in (postgres, mariadb, mssql):
        statement = module._PURGE_BATCH_TAGGED.replace("`", "")
        where = statement.split("WHERE", 1)[1]
        assert "ai_agent_code = " in where, module.__name__
        assert statement.lstrip().upper().startswith("DELETE")
    # Postgres deletes through a sub-select, so the outer DELETE carries the tag as well.
    assert postgres._PURGE_BATCH_TAGGED.startswith(
        "DELETE FROM nova_pulseiq.pulseiq_agents_run WHERE ai_agent_code = %s"
    )


def test_the_tag_scoped_purge_leaves_untagged_rows_alone() -> None:
    from datetime import UTC, datetime
    from decimal import Decimal

    from pulseiq_agents.platform.db.interface import RunRecord
    from pulseiq_agents.platform.ids import new_id

    def row(code: str) -> RunRecord:
        when = datetime(2001, 1, 1, tzinfo=UTC)
        return RunRecord(
            id=new_id(), tenant_id="T", company_code="T", branch_code="T", ai_agent_code=code,
            ai_agent_version="1", prompt_version="v1", model_name="m", caller_code="job",
            status_code="succeeded", input_token_count=0, output_token_count=0,
            model_cost_amount=Decimal(0), model_cost_currency_code="USD", duration_ms=0,
            correlation_id="c", created_by="X", created_on=when, updated_by="X", updated_on=when,
            updated_at="x",
        )  # fmt: skip

    store = InMemoryRunStore(rows=[row("zz_db_test"), row("diagnostics")])

    assert store.purge_batch(datetime.now(UTC), 1000, ai_agent_code="zz_db_test") == 1
    assert [r.ai_agent_code for r in store.rows] == ["diagnostics"]
