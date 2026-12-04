"""Check every column of this service's tables against the Nova naming registry.

    uv run python tools/check_naming_registry.py [--registry PATH]

Reads the column names from the Postgres migration script (the three dialects share them; a unit
test checks that) and looks each one up in ``nova_db_column`` of novadhruv's
``dev-tools/naming-registry.db``. Prints each name as registered (with the registry's meaning, so a
clash in meaning can be seen) or NEW. New names must be added by the patch in
``handover/novadhruv/naming-registry.patch`` before the migration is used.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parent.parent
SCRIPT = (
    REPOSITORY
    / "src/pulseiq_agents/platform/db/migrations/postgres/V001__create_pulseiq_agents_run.sql"
)
DEFAULT_REGISTRY = REPOSITORY.parent / "Nova/dotnet/novadhruv/dev-tools/naming-registry.db"


def columns_in_script(sql: str) -> list[str]:
    body = sql[sql.index("(") + 1 : sql.index("CONSTRAINT pk_")]
    return re.findall(r"^\s{4}(\w+)\s", body, flags=re.MULTILINE)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    registry: Path = parser.parse_args().registry
    if not registry.exists():
        print(f"naming registry not found: {registry}", file=sys.stderr)
        return 2
    columns = columns_in_script(SCRIPT.read_text(encoding="utf-8"))
    new: list[str] = []
    with sqlite3.connect(registry) as connection:
        for column in columns:
            row = connection.execute(
                "SELECT id, description FROM nova_db_column WHERE canonical_name = ?", (column,)
            ).fetchone()
            if row is None:
                new.append(column)
                print(f"NEW         {column}")
            else:
                print(f"registered  {column:26s} (id {row[0]}): {str(row[1])[:90]}")
        for table in ("pulseiq_agents_run", "migration_journal_pulseiq_agents"):
            row = connection.execute(
                "SELECT id FROM nova_db_table WHERE canonical_name = ?", (table,)
            ).fetchone()
            print(f"{'registered' if row else 'NEW':11s} table {table}")
    print(f"{len(columns)} columns, {len(new)} new: {', '.join(new) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
