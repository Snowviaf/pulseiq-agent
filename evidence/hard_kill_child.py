"""Child process for ``evidence/test_summary_hard_kill.py``: claims one transcript on a real
database, starts summarising it with a model that never answers, says CLAIMED, and waits to be
killed. Run as ``python -m evidence.hard_kill_child <db_type> <item> <transcript_id>``."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID

from evidence.items import setting_for
from evidence.test_database import _store
from pulseiq_agents.agents.call_summary import CallSummaryInput, workflow
from pulseiq_agents.platform.db.register import SummaryRegister
from pulseiq_agents.platform.run_context import ModelCall, ModelResult, RunContext

TEXT = " ".join(["word"] * 60)  # long enough to reach the model


class NeverAnswers:
    async def call(self, call: ModelCall, context: RunContext) -> ModelResult:
        del call, context
        print("CLAIMED", flush=True)  # noqa: T201 - the signal to the parent test
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


async def main(db_type: str, item: str, transcript_id: UUID) -> None:
    register = SummaryRegister(_store(db_type, setting_for(item)))  # type: ignore[arg-type]
    claimant = workflow.Claimant("ZZDBTEST", "TEST", "TB", "job", "DBTEST", "pulseiq-agents")
    now = datetime.now(UTC)
    claimed = await workflow.claim(register, claimant, transcript_id, now, timedelta(minutes=10))
    assert claimed is not None
    context = RunContext(
        tenant_id="ZZDBTEST", company_code="TEST", branch_code="TB", acting_user="DBTEST",
        caller_code="job", correlation_id="hard-kill", origin="pulseiq-agents",
        gateway=NeverAnswers(),
    )  # fmt: skip
    await workflow.summarise_claimed(
        register, claimed, transcript_id, CallSummaryInput(transcript_text=TEXT), context,
        lambda: datetime.now(UTC),
    )  # fmt: skip


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2], UUID(sys.argv[3])))
