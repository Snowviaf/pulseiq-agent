"""The expected column types of pulseiq_agents_run, as information_schema reports them."""

from __future__ import annotations

_TEXT = {
    "tenant_id",
    "company_code",
    "branch_code",
    "ai_agent_code",
    "ai_agent_version",
    "prompt_version",
    "model_name",
    "caller_code",
    "status_code",
    "failure_class_code",
    "model_cost_currency_code",
    "correlation_id",
    "created_by",
    "updated_by",
    "updated_at",
}
_INT = {"input_token_count", "output_token_count", "duration_ms", "lock_ver"}


def _types(
    text: str, integer: str, uuid: str, decimal: str, boolean: str, timestamp: str
) -> dict[str, str]:
    types = dict.fromkeys(_TEXT, text) | dict.fromkeys(_INT, integer)
    types |= {
        "id": uuid,
        "model_cost_amount": decimal,
        "frz_ind": boolean,
        "created_on": timestamp,
        "updated_on": timestamp,
    }
    return types


EXPECTED_TABLE_COLUMNS = {
    "Postgres": _types(
        "character varying", "integer", "uuid", "numeric", "boolean", "timestamp with time zone"
    ),
    "MariaDb": _types("varchar", "int", "char", "decimal", "tinyint", "datetime"),
    "MsSql": _types("nvarchar", "int", "uniqueidentifier", "decimal", "bit", "datetime2"),
}


TEXT_WIDTHS = {
    "tenant_id": 10,
    "company_code": 10,
    "branch_code": 10,
    "ai_agent_code": 50,
    "ai_agent_version": 20,
    "prompt_version": 20,
    "model_name": 100,
    "caller_code": 10,
    "status_code": 20,
    "failure_class_code": 20,
    "model_cost_currency_code": 3,
    "correlation_id": 100,
    "created_by": 10,
    "updated_by": 10,
    "updated_at": 50,
}
"""Character widths, as the V001 scripts declare them (the same in every dialect)."""

NULLABLE = {"failure_class_code"}
"""The only column that may be NULL."""


# --- pulseiq_agents_summary (V002) --------------------------------------------------------------

_SUMMARY_TEXT = {
    "tenant_id",
    "company_code",
    "branch_code",
    "status_code",
    "caller_code",
    "headline",
    "content_hash",
    "failure_class_code",
    "failure_message_code",
    "ai_agent_version",
    "prompt_version",
    "model_name",
    "created_by",
    "updated_by",
    "updated_at",
}
_SUMMARY_INT = {"attempt_count", "warning_count", "lock_ver"}
_SUMMARY_UUID = {"id", "transcript_id", "run_id"}
_SUMMARY_TIMESTAMP = {"claimed_on", "summarised_on", "created_on", "updated_on"}


def _summary_types(
    text: str, long_text: str, integer: str, uuid: str, boolean: str, timestamp: str
) -> dict[str, str]:
    types = dict.fromkeys(_SUMMARY_TEXT, text) | dict.fromkeys(_SUMMARY_INT, integer)
    types |= dict.fromkeys(_SUMMARY_UUID, uuid) | dict.fromkeys(_SUMMARY_TIMESTAMP, timestamp)
    return types | {"summary_json": long_text, "frz_ind": boolean}


EXPECTED_SUMMARY_COLUMNS = {
    "Postgres": _summary_types(
        "character varying", "text", "integer", "uuid", "boolean", "timestamp with time zone"
    ),
    "MariaDb": _summary_types("varchar", "longtext", "int", "char", "tinyint", "datetime"),
    "MsSql": _summary_types("nvarchar", "nvarchar", "int", "uniqueidentifier", "bit", "datetime2"),
}

SUMMARY_TEXT_WIDTHS = {
    "tenant_id": 10,
    "company_code": 10,
    "branch_code": 10,
    "status_code": 20,
    "caller_code": 10,
    "headline": 200,
    "content_hash": 64,
    "failure_class_code": 30,
    "failure_message_code": 50,
    "ai_agent_version": 20,
    "prompt_version": 20,
    "model_name": 100,
    "created_by": 10,
    "updated_by": 10,
    "updated_at": 50,
}
"""Character widths, as the V002 scripts declare them. ``summary_json`` is unbounded: MSSQL reports
nvarchar(max) as -1; it is checked on its own."""

SUMMARY_NULLABLE = {
    "summary_json",
    "headline",
    "content_hash",
    "failure_class_code",
    "failure_message_code",
    "ai_agent_version",
    "prompt_version",
    "model_name",
    "summarised_on",
    "run_id",
}
