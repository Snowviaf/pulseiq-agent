"""Check every column and table of this service against the Nova naming registry.

    uv run python tools/check_naming_registry.py [--registry PATH]

Reads the column names from the Postgres migration scripts (the three dialects share them; a unit
test checks that) and looks each one up in novadhruv's ``dev-tools/naming-registry.sql``, and in
the names this service's handover patches add (``handover/novadhruv/04-naming-registry.patch``
for M1-S0, ``06-naming-registry-call-summary.patch`` for M1-S1). Prints each name as registered
(with its id and meaning, so a clash in meaning can be seen), as added by a patch, or as MISSING.

Exit code 0 only when no name is missing. Reads novadhruv; never writes to it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parent.parent
MIGRATIONS = REPOSITORY / "src/pulseiq_agents/platform/db/migrations/postgres"
PATCHES = (
    REPOSITORY / "handover/novadhruv/04-naming-registry.patch",
    REPOSITORY / "handover/novadhruv/06-naming-registry-call-summary.patch",
)
DEFAULT_REGISTRY = REPOSITORY.parent / "Nova/dotnet/novadhruv/dev-tools/naming-registry.sql"
_ROW = re.compile(r"^\+?\s*\(\s*(\d+),\s*'([a-z0-9_]+)',\s*'(.*)$", re.MULTILINE)
_TABLE = re.compile(r"CREATE TABLE IF NOT EXISTS nova_pulseiq\.(\w+)")


def columns_in_script(sql: str) -> list[str]:
    body = sql[sql.index("(") + 1 : sql.index("CONSTRAINT pk_")]
    return re.findall(r"^\s{4}(\w+)\s", body, flags=re.MULTILINE)


def registered(text: str) -> dict[str, tuple[int, str]]:
    """Canonical name to (id, start of description), for tables and columns alike."""
    return {name: (int(number), rest[:90]) for number, name, rest in _ROW.findall(text)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    registry: Path = parser.parse_args().registry
    if not registry.exists():
        print(f"naming registry not found: {registry}", file=sys.stderr)
        return 2
    in_registry = registered(registry.read_text(encoding="utf-8"))
    from_patches = {
        name: (number, patch.name)
        for patch in PATCHES
        for number, name, _rest in _ROW.findall(
            "\n".join(
                line
                for line in patch.read_text(encoding="utf-8").splitlines()
                if line.startswith("+")
            )
        )
    }
    missing: list[str] = []
    for script in sorted(MIGRATIONS.glob("V*.sql")):
        sql = script.read_text(encoding="utf-8")
        tables = _TABLE.findall(sql)
        print(f"== {script.name}")
        for name in [*(f"table:{t}" for t in tables), *columns_in_script(sql)]:
            bare = name.removeprefix("table:")
            if bare in in_registry:
                number, meaning = in_registry[bare]
                print(f"  registered  {name:28s} (id {number}): {meaning}")
            elif bare in from_patches:
                number, patch_name = from_patches[bare]
                print(f"  in patch    {name:28s} (id {number}, provisional): {patch_name}")
            else:
                missing.append(name)
                print(f"  MISSING     {name}")
    print(f"{len(missing)} name(s) missing: {', '.join(missing) or '-'}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
