"""In-memory stand-ins for unit tests. The real dialect stores are tested in tests/db."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pulseiq_agents.platform.db.interface import RunRecord


@dataclass
class InMemoryRunStore:
    """Implements RunStore with a list. ``reachable=False`` makes every call fail."""

    rows: list[RunRecord] = field(default_factory=list)
    applied: set[str] = field(default_factory=set)
    reachable: bool = True

    def _check(self) -> None:
        if not self.reachable:
            raise ConnectionError("database down")

    def ping(self) -> None:
        self._check()

    def applied_scripts(self) -> set[str]:
        self._check()
        return set(self.applied)

    def insert_run(self, record: RunRecord) -> None:
        self._check()
        self.rows.append(record)

    def get_run(self, run_id: UUID) -> RunRecord | None:
        self._check()
        return next((row for row in self.rows if row.id == run_id), None)

    def cost_since(self, since_utc: datetime) -> Decimal:
        self._check()
        return sum(
            (row.model_cost_amount for row in self.rows if row.created_on >= since_utc), Decimal(0)
        )

    def purge_batch(
        self, created_before_utc: datetime, batch_size: int, ai_agent_code: str | None = None
    ) -> int:
        self._check()
        old = [
            row
            for row in self.rows
            if row.created_on < created_before_utc
            and (ai_agent_code is None or row.ai_agent_code == ai_agent_code)
        ][:batch_size]
        for row in old:
            self.rows.remove(row)
        return len(old)


@dataclass
class InMemoryMigrationRunner:
    applied: list[str] = field(default_factory=list)
    journal_created: bool = False

    def ensure_journal(self) -> None:
        self.journal_created = True

    def applied_scripts(self) -> set[str]:
        return set(self.applied)

    def apply(self, script_name: str, sql: str) -> None:
        assert sql.strip()
        self.applied.append(script_name)
