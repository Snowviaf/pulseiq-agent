"""The one interface to this service's own tables, whatever the database.

Each dialect (MSSQL, Postgres, MariaDB) implements :class:`RunStore` in its own module and keeps
all its SQL there. The rest of the service sees only this interface and :class:`RunRecord`.

The methods are blocking (the database drivers are);
:class:`~pulseiq_agents.platform.db.register.RunRegister` runs them off the event loop.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CallerCode = Literal["api", "job"]
StatusCode = Literal["succeeded", "failed"]

DATABASE_NAME = "nova_pulseiq"
RUN_TABLE = "pulseiq_agents_run"
SUMMARY_TABLE = "pulseiq_agents_summary"
JOURNAL_TABLE = "migration_journal_pulseiq_agents"


class RunRecord(BaseModel):
    """One row of ``pulseiq_agents_run``: one model call. Never any prompt text or reply."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    tenant_id: str = Field(max_length=10)
    company_code: str = Field(max_length=10)
    branch_code: str = Field(max_length=10)
    ai_agent_code: str = Field(max_length=50)
    ai_agent_version: str = Field(max_length=20)
    prompt_version: str = Field(max_length=20)
    model_name: str = Field(max_length=100)
    caller_code: CallerCode
    status_code: StatusCode
    failure_class_code: str | None = Field(default=None, max_length=20)
    input_token_count: int = Field(ge=0)
    output_token_count: int = Field(ge=0)
    model_cost_amount: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    model_cost_currency_code: str = Field(min_length=3, max_length=3)
    duration_ms: int = Field(ge=0)
    correlation_id: str = Field(max_length=100)
    lock_ver: int = 0
    frz_ind: bool = False
    created_by: str = Field(max_length=10)
    created_on: datetime
    updated_by: str = Field(max_length=10)
    updated_on: datetime
    updated_at: str = Field(max_length=50)


class RunStore(Protocol):
    """What the service needs from its tables. One implementation per dialect."""

    def ping(self) -> None:
        """Open a connection and run ``SELECT 1``. Raises on any failure."""

    def applied_scripts(self) -> set[str]:
        """The script names in ``migration_journal_pulseiq_agents``."""

    def insert_run(self, record: RunRecord) -> None:
        """Write one run row."""

    def get_run(self, run_id: UUID) -> RunRecord | None:
        """Read one run row back (for checks and tests)."""

    def cost_since(self, since_utc: datetime) -> Decimal:
        """Total ``model_cost_amount`` of rows created at or after ``since_utc``."""

    def purge_batch(
        self, created_before_utc: datetime, batch_size: int, ai_agent_code: str | None = None
    ) -> int:
        """Delete at most ``batch_size`` rows created before the cut-off; return how many.

        The service never passes ``ai_agent_code``. The evidence run always does, so that every
        statement it issues that deletes data names its own test tag in the WHERE clause.
        """


# --- pulseiq_agents_summary (M1-S1) --------------------------------------------------------------

SummaryStatusCode = Literal["summarising", "ready", "failed"]
"""As stored. ``pending`` is never stored: a transcript with no row is pending."""


class SummaryRecord(BaseModel):
    """One row of ``pulseiq_agents_summary``: the summary of one transcript, and its claim.

    ``summary_json`` and ``headline`` hold the client's words: never logged, never in a run row.
    Unique on (``tenant_id``, ``transcript_id``) (ruling X63).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    tenant_id: str = Field(max_length=10)
    company_code: str = Field(max_length=10)
    branch_code: str = Field(max_length=10)
    transcript_id: UUID
    status_code: SummaryStatusCode
    claimed_on: datetime
    caller_code: CallerCode
    attempt_count: int = Field(ge=1)
    summary_json: str | None = None
    headline: str | None = Field(default=None, max_length=200)
    warning_count: int = Field(default=0, ge=0)
    content_hash: str | None = Field(default=None, max_length=64)
    failure_class_code: str | None = Field(default=None, max_length=30)
    failure_message_code: str | None = Field(default=None, max_length=50)
    ai_agent_version: str | None = Field(default=None, max_length=20)
    prompt_version: str | None = Field(default=None, max_length=20)
    model_name: str | None = Field(default=None, max_length=100)
    summarised_on: datetime | None = None
    run_id: UUID | None = None
    lock_ver: int = 0
    frz_ind: bool = False
    created_by: str = Field(max_length=10)
    created_on: datetime
    updated_by: str = Field(max_length=10)
    updated_on: datetime
    updated_at: str = Field(max_length=50)

    def __repr__(self) -> str:  # the client's words never reach a log line or a traceback
        return (
            f"SummaryRecord(transcript_id={self.transcript_id}, status_code={self.status_code!r}, "
            f"lock_ver={self.lock_ver}, attempt_count={self.attempt_count})"
        )

    __str__ = __repr__


class SummaryState(BaseModel):
    """What the calls list needs from a row, without ``summary_json``."""

    model_config = ConfigDict(frozen=True)

    transcript_id: UUID
    status_code: SummaryStatusCode
    claimed_on: datetime
    headline: str | None
    warning_count: int

    def __repr__(self) -> str:
        return f"SummaryState(transcript_id={self.transcript_id}, status_code={self.status_code!r})"

    __str__ = __repr__


class SummaryClaim(BaseModel):
    """A request to claim a transcript for summarising.

    Wins when there is no row (insert), or when the row is ``failed``, or ``summarising`` with
    ``claimed_on`` before ``stale_before`` (a run that died). The take-over is one conditional
    UPDATE, so two runs racing for one transcript cannot both win.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    tenant_id: str = Field(max_length=10)
    company_code: str = Field(max_length=10)
    branch_code: str = Field(max_length=10)
    transcript_id: UUID
    caller_code: CallerCode
    claimed_on: datetime
    stale_before: datetime
    acting_user: str = Field(max_length=10)
    updated_at: str = Field(max_length=50)


class ClaimResult(BaseModel):
    """A claim won: the row's ``lock_ver`` now (the finish must present it) and the attempt."""

    model_config = ConfigDict(frozen=True)

    lock_ver: int
    attempt_count: int


class SummaryOutcome(BaseModel):
    """How a claimed attempt ended: ``ready`` with a summary, or ``failed`` with why."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status_code: Literal["ready", "failed"]
    summary_json: str | None = None
    headline: str | None = Field(default=None, max_length=200)
    warning_count: int = Field(default=0, ge=0)
    content_hash: str | None = Field(default=None, max_length=64)
    failure_class_code: str | None = Field(default=None, max_length=30)
    failure_message_code: str | None = Field(default=None, max_length=50)
    ai_agent_version: str | None = Field(default=None, max_length=20)
    prompt_version: str | None = Field(default=None, max_length=20)
    model_name: str | None = Field(default=None, max_length=100)
    summarised_on: datetime | None = None
    run_id: UUID | None = None
    acting_user: str = Field(max_length=10)
    updated_on: datetime
    updated_at: str = Field(max_length=50)

    def __repr__(self) -> str:
        return f"SummaryOutcome(status_code={self.status_code!r})"

    __str__ = __repr__


class SummaryStore(Protocol):
    """What the call summary needs from ``pulseiq_agents_summary``. One implementation per
    dialect, in the same module as its :class:`RunStore`."""

    def claim_summary(self, claim: SummaryClaim) -> ClaimResult | None:
        """Claim the transcript; ``None`` when another run holds it or it is ``ready``."""

    def finish_summary(
        self, tenant_id: str, transcript_id: UUID, expected_lock_ver: int, outcome: SummaryOutcome
    ) -> bool:
        """Write the outcome if the row is still ``summarising`` at ``expected_lock_ver``.

        False when the claim was taken over meanwhile: the late run's result is dropped.
        """

    def summary_states(self, tenant_id: str, transcript_ids: list[UUID]) -> list[SummaryState]:
        """The rows for these transcripts (any order; transcripts with no row are left out)."""

    def get_summary(self, tenant_id: str, transcript_id: UUID) -> SummaryRecord | None:
        """The whole row, or ``None`` (pending)."""

    def purge_summary_batch(
        self, updated_before_utc: datetime, batch_size: int, tenant_id: str | None = None
    ) -> int:
        """Delete at most ``batch_size`` rows last changed before the cut-off; return how many.

        The service never passes ``tenant_id``; the evidence run always does (its test tag).
        """


class DatabaseStore(RunStore, SummaryStore, Protocol):
    """Both tables: what each dialect module implements."""


class MigrationRunner(Protocol):
    """Applies migration scripts. Postgres and MariaDB only: there is no MSSQL implementation."""

    def ensure_journal(self) -> None:
        """Create ``migration_journal_pulseiq_agents`` if it does not exist."""

    def applied_scripts(self) -> set[str]:
        """The script names already in the journal."""

    def apply(self, script_name: str, sql: str) -> None:
        """Run one script and write its journal row."""
