"""In-memory stand-ins for unit tests. The real dialect stores are tested in tests/db."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pulseiq_agents.platform.db.interface import (
    ClaimResult,
    RunRecord,
    SummaryClaim,
    SummaryOutcome,
    SummaryRecord,
    SummaryState,
)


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
class InMemorySummaryStore:
    """Implements SummaryStore with a dict, with the SQL stores' claim rules, under a lock so
    threads racing for one transcript behave as two database sessions would."""

    rows: dict[tuple[str, UUID], SummaryRecord] = field(default_factory=dict)
    reachable: bool = True
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _check(self) -> None:
        if not self.reachable:
            raise ConnectionError("database down")

    def claim_summary(self, claim: SummaryClaim) -> ClaimResult | None:
        self._check()
        key = (claim.tenant_id, claim.transcript_id)
        with self._lock:
            row = self.rows.get(key)
            if row is None:
                self.rows[key] = SummaryRecord(
                    id=claim.id,
                    tenant_id=claim.tenant_id,
                    company_code=claim.company_code,
                    branch_code=claim.branch_code,
                    transcript_id=claim.transcript_id,
                    status_code="summarising",
                    claimed_on=claim.claimed_on,
                    caller_code=claim.caller_code,
                    attempt_count=1,
                    created_by=claim.acting_user,
                    created_on=claim.claimed_on,
                    updated_by=claim.acting_user,
                    updated_on=claim.claimed_on,
                    updated_at=claim.updated_at,
                )
                return ClaimResult(lock_ver=0, attempt_count=1)
            stale = row.status_code == "summarising" and row.claimed_on < claim.stale_before
            if row.frz_ind or not (row.status_code == "failed" or stale):
                return None
            taken = row.model_copy(
                update={
                    "status_code": "summarising",
                    "claimed_on": claim.claimed_on,
                    "caller_code": claim.caller_code,
                    "company_code": claim.company_code,
                    "branch_code": claim.branch_code,
                    "attempt_count": row.attempt_count + 1,
                    "failure_class_code": None,
                    "failure_message_code": None,
                    "lock_ver": row.lock_ver + 1,
                    "updated_by": claim.acting_user,
                    "updated_on": claim.claimed_on,
                    "updated_at": claim.updated_at,
                }
            )
            self.rows[key] = taken
            return ClaimResult(lock_ver=taken.lock_ver, attempt_count=taken.attempt_count)

    def finish_summary(
        self, tenant_id: str, transcript_id: UUID, expected_lock_ver: int, outcome: SummaryOutcome
    ) -> bool:
        self._check()
        key = (tenant_id, transcript_id)
        with self._lock:
            row = self.rows.get(key)
            if row is None or row.lock_ver != expected_lock_ver or row.status_code != "summarising":
                return False
            values = outcome.model_dump(exclude={"acting_user"})
            values |= {"updated_by": outcome.acting_user, "lock_ver": row.lock_ver + 1}
            self.rows[key] = row.model_copy(update=values)
            return True

    def summary_states(self, tenant_id: str, transcript_ids: list[UUID]) -> list[SummaryState]:
        self._check()
        wanted = set(transcript_ids)
        return [
            SummaryState(
                transcript_id=row.transcript_id,
                status_code=row.status_code,
                claimed_on=row.claimed_on,
                headline=row.headline,
                warning_count=row.warning_count,
            )
            for (tenant, transcript_id), row in self.rows.items()
            if tenant == tenant_id and transcript_id in wanted
        ]

    def get_summary(self, tenant_id: str, transcript_id: UUID) -> SummaryRecord | None:
        self._check()
        return self.rows.get((tenant_id, transcript_id))

    def purge_summary_batch(
        self, updated_before_utc: datetime, batch_size: int, tenant_id: str | None = None
    ) -> int:
        self._check()
        with self._lock:
            old = [
                key
                for key, row in self.rows.items()
                if row.updated_on < updated_before_utc
                and (tenant_id is None or key[0] == tenant_id)
            ][:batch_size]
            for key in old:
                del self.rows[key]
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
