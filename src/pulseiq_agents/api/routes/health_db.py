"""``GET /health/db``: the PulseIQ store is reachable. No token needed.

200: the body of Nova.PulseIQ.Api's ``PulseIqDbHealthEndpoint.cs`` (database, db_type, status,
latency_ms), plus ``reachable``. 503: Problem Details with the same members as extensions, as the
Nova.Gmail.Api contract documents its ``/health/db``. The driver's error message is never returned;
it goes to the log.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from pulseiq_agents.api.problems import problem_response
from pulseiq_agents.api.security import services_of
from pulseiq_agents.platform.config import DbType

router = APIRouter(tags=["health"])

UNREACHABLE_TYPE = "urn:nova:pulseiq-agents:database-unreachable"


class DatabaseHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: str
    db_type: DbType
    status: Literal["healthy"]
    reachable: bool
    latency_ms: int


_UNREACHABLE: dict[str, Any] = {
    "description": "The database did not answer. Problem Details with extension members.",
    "content": {
        "application/problem+json": {
            "schema": {
                "allOf": [
                    {"$ref": "#/components/schemas/ProblemDetails"},
                    {
                        "type": "object",
                        "properties": {
                            "database": {"type": "string"},
                            "db_type": {"type": "string", "enum": ["MsSql", "Postgres", "MariaDb"]},
                            "reachable": {"type": "boolean"},
                            "latency_ms": {"type": "integer"},
                        },
                    },
                ]
            }
        }
    },
}


@router.get(
    "/health/db",
    operation_id="pulseiqAgentsHealthDb",
    summary="Check the PulseIQ store is reachable.",
    response_model=DatabaseHealthResponse,
    responses={503: _UNREACHABLE},
)
async def health_db(request: Request) -> JSONResponse:
    register = services_of(request).run_register
    health = await register.health()
    if not health.reachable:
        return problem_response(
            503,
            type_uri=UNREACHABLE_TYPE,
            title=f"{register.database_name} did not answer",
            extensions={
                "database": register.database_name,
                "db_type": register.db_type,
                "reachable": False,
                "latency_ms": health.latency_ms,
            },
        )
    body = DatabaseHealthResponse(
        database=register.database_name,
        db_type=register.db_type,
        status="healthy",
        reachable=True,
        latency_ms=health.latency_ms,
    )
    return JSONResponse(body.model_dump())
