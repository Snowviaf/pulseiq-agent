"""The evidence items, and how a test gets an item's setting (failing, never skipping)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

MISSING = "MISSING:"
REPOSITORY = Path(__file__).parent.parent
CIPHER_SAMPLE = REPOSITORY / "evidence" / "fixtures" / "nova_cipher_sample.json"


@dataclass(frozen=True)
class EvidenceItem:
    name: str
    needs: str
    """The environment variable, or the file, the item needs."""
    how_to_provide: str
    held_reason: str | None = None
    """Set while the expert holds the item: a missing setting then reports as held."""


ITEMS: dict[str, EvidenceItem] = {
    "postgres": EvidenceItem(
        "postgres",
        "PULSEIQ_TEST_POSTGRES",
        'a libpq connection string to a test database; locally: eval "$(tools/local_db.sh env)"',
    ),
    "mariadb": EvidenceItem(
        "mariadb",
        "PULSEIQ_TEST_MARIADB",
        'a JSON object of PyMySQL arguments; locally: eval "$(tools/local_db.sh env)"',
    ),
    "mssql": EvidenceItem(
        "mssql",
        "PULSEIQ_TEST_MSSQL",
        "an ODBC connection string as pulseiq_agents, set by DevOps on STUK staging after the DBA "
        "has run the script and grants; see docs/install-guide.md section 6",
    ),
    "cipher": EvidenceItem(
        "cipher",
        "evidence/fixtures/nova_cipher_sample.json",
        "a sample made by `nova-cipher encrypt` with a throwaway key (owed by RJ or DevOps, Q28)",
    ),
}


def setting_for(item_name: str) -> str:
    """The item's setting, or a failure that names what is missing and how to provide it."""
    item = ITEMS[item_name]
    if item_name == "cipher":
        if CIPHER_SAMPLE.exists():
            return str(CIPHER_SAMPLE)
        value = ""
    else:
        value = os.environ.get(item.needs, "")
    if not value:
        held = f" HELD: {item.held_reason}." if item.held_reason else ""
        pytest.fail(
            f"{MISSING} {item.needs} is not set ({item.how_to_provide}).{held}", pytrace=False
        )
    return value
