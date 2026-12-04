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
