"""``GET /health``: the service is running. No token needed."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """The same body the .NET services send (``Program.cs``, ``WriteJsonHealthResponse``)."""

    model_config = ConfigDict(extra="forbid")
    status: str


@router.get(
    "/health",
    operation_id="pulseiqAgentsHealth",
    summary="Check the service is running.",
    response_model=HealthResponse,
)
async def health() -> HealthResponse:
    return HealthResponse(status="Healthy")
