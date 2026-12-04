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


class MigrationRunner(Protocol):
    """Applies migration scripts. Postgres and MariaDB only: there is no MSSQL implementation."""

    def ensure_journal(self) -> None:
        """Create ``migration_journal_pulseiq_agents`` if it does not exist."""

    def applied_scripts(self) -> set[str]:
        """The script names already in the journal."""

    def apply(self, script_name: str, sql: str) -> None:
        """Run one script and write its journal row."""
