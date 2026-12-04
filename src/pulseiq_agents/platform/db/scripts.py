"""The migration scripts shipped inside the package, and their journal names.

Scripts live in ``pulseiq_agents/platform/db/migrations/<dialect>/V###__name.sql`` and run in name
order. A script's journal name is ``pulseiq_agents.migrations.<dialect>.<file name>``, in the same
spirit as the .NET services' embedded-resource names.

At start-up the service checks that every script for its dialect is in the journal, and refuses to
start otherwise (expert reply Q17). On MSSQL the DBA's script writes that row; on Postgres and
MariaDB ``pulseiq-agents migrate`` does.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from pulseiq_agents.platform.config import DbType

_FOLDER = {"MsSql": "mssql", "Postgres": "postgres", "MariaDb": "mariadb"}


@dataclass(frozen=True)
class Script:
    journal_name: str
    sql: str


def scripts_for(db_type: DbType) -> list[Script]:
    """Every migration script for a dialect, in the order they must run."""
    folder = _FOLDER[db_type]
    directory = resources.files("pulseiq_agents.platform.db") / "migrations" / folder
    files = sorted(
        (entry for entry in directory.iterdir() if entry.name.endswith(".sql")),
        key=lambda entry: entry.name,
    )
    return [
        Script(
            journal_name=f"pulseiq_agents.migrations.{folder}.{entry.name}",
            sql=entry.read_text(encoding="utf-8"),
        )
        for entry in files
    ]


def split_statements(sql: str) -> list[str]:
    """Split a script into statements.

    Our scripts follow two rules that make this simple and safe: comments are whole lines starting
    with ``--``, and every statement ends with ``;`` at the end of a line. Neither driver is asked
    to run several statements in one call.
    """
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        current.append(line)
        if line.rstrip().endswith(";"):
            statement = "\n".join(current).strip().removesuffix(";").strip()
            if statement:
                statements.append(statement)
            current = []
    if "\n".join(current).strip():
        raise ValueError("the script does not end with ';'")
    return statements
