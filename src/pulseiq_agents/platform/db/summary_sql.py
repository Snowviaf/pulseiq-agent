"""The parameter lists of the summary statements, shared by the three dialects.

Each dialect writes its own SQL (placeholders and quoting differ) but binds the values in the
order given here, so the three cannot drift apart. Column names are constants; values are always
bound, never formatted into the SQL.
"""

from __future__ import annotations

from typing import Any

from pulseiq_agents.platform.db.interface import SummaryClaim, SummaryOutcome, SummaryRecord

COLUMNS = tuple(SummaryRecord.model_fields)
STATE_COLUMNS = ("transcript_id", "status_code", "claimed_on", "headline", "warning_count")
UUID_COLUMNS = frozenset({"id", "transcript_id", "run_id"})
TIMESTAMP_COLUMNS = ("claimed_on", "summarised_on", "created_on", "updated_on")
IN_LIST_CHUNK = 500
"""Transcript ids per ``IN (...)`` list. MSSQL takes at most 2,100 parameters in one statement."""

# INSERT of a new claim: the columns given by the statement, in this order. The others take the
# fixed values the statement writes: status 'summarising', attempt_count 1, warning_count 0,
# lock_ver 0, frz_ind false.
CLAIM_INSERT_COLUMNS = (
    "id",
    "tenant_id",
    "company_code",
    "branch_code",
    "transcript_id",
    "claimed_on",
    "caller_code",
    "created_by",
    "created_on",
    "updated_by",
    "updated_on",
    "updated_at",
)


def claim_insert_values(claim: SummaryClaim) -> list[Any]:
    return [
        claim.id,
        claim.tenant_id,
        claim.company_code,
        claim.branch_code,
        claim.transcript_id,
        claim.claimed_on,
        claim.caller_code,
        claim.acting_user,
        claim.claimed_on,
        claim.acting_user,
        claim.claimed_on,
        claim.updated_at,
    ]


# Take-over UPDATE: SET (these columns = values) ... WHERE tenant_id, transcript_id and
# (status 'failed' or status 'summarising' with claimed_on < stale_before).
TAKEOVER_SET_COLUMNS = (
    "claimed_on",
    "caller_code",
    "company_code",
    "branch_code",
    "updated_by",
    "updated_on",
    "updated_at",
)
TAKEOVER_WHERE_COLUMNS = ("tenant_id", "transcript_id", "claimed_on")


def takeover_values(claim: SummaryClaim) -> list[Any]:
    return [
        claim.claimed_on,
        claim.caller_code,
        claim.company_code,
        claim.branch_code,
        claim.acting_user,
        claim.claimed_on,
        claim.updated_at,
        claim.tenant_id,
        claim.transcript_id,
        claim.stale_before,
    ]


# Finish UPDATE: SET (these) ... WHERE tenant_id, transcript_id, lock_ver and status 'summarising'.
FINISH_SET_COLUMNS = (
    "status_code",
    "summary_json",
    "headline",
    "warning_count",
    "content_hash",
    "failure_class_code",
    "failure_message_code",
    "ai_agent_version",
    "prompt_version",
    "model_name",
    "summarised_on",
    "run_id",
    "updated_by",
    "updated_on",
    "updated_at",
)
FINISH_WHERE_COLUMNS = ("tenant_id", "transcript_id", "lock_ver")


def finish_values(
    tenant_id: str, transcript_id: Any, expected_lock_ver: int, outcome: SummaryOutcome
) -> list[Any]:
    return [
        outcome.status_code,
        outcome.summary_json,
        outcome.headline,
        outcome.warning_count,
        outcome.content_hash,
        outcome.failure_class_code,
        outcome.failure_message_code,
        outcome.ai_agent_version,
        outcome.prompt_version,
        outcome.model_name,
        outcome.summarised_on,
        outcome.run_id,
        outcome.acting_user,
        outcome.updated_on,
        outcome.updated_at,
        tenant_id,
        transcript_id,
        expected_lock_ver,
    ]


def chunks[T](items: list[T], size: int = IN_LIST_CHUNK) -> list[list[T]]:
    return [items[start : start + size] for start in range(0, len(items), size)]
