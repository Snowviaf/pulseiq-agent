"""``GET /health/db``: the PulseIQ store is reachable. No token needed.

The body follows Nova.PulseIQ.Api's ``PulseIqDbHealthEndpoint.cs`` (database, db_type, status,
latency_ms), plus ``reachable``. Unlike that endpoint it never returns the driver's error message:
the reason goes to the log.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from pulseiq_agents.api.security import services_of

router = APIRouter(tags=["health"])


class DatabaseHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: str
    db_type: str
    status: Literal["healthy", "unhealthy"]
    reachable: bool
    latency_ms: int


@router.get(
    "/health/db",
    operation_id="pulseiqAgentsHealthDb",
    summary="Check the PulseIQ store is reachable.",
    response_model=DatabaseHealthResponse,
    responses={
        503: {"model": DatabaseHealthResponse, "description": "The database is not reachable."}
    },
)
async def health_db(request: Request) -> JSONResponse:
    register = services_of(request).run_register
    health = await register.health()
    body = DatabaseHealthResponse(
        database=register.database_name,
        db_type=register.db_type,
        status="healthy" if health.reachable else "unhealthy",
        reachable=health.reachable,
        latency_ms=health.latency_ms,
    )
    return JSONResponse(body.model_dump(), status_code=200 if health.reachable else 503)
