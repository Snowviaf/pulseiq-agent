"""``POST /api/v1/diagnostics/model-check``: the API caller of the ``diagnostics`` agent.

Acts as the signed-in user, caller code ``api``. Tenant and user come from the token; company and
branch from the request body; ``updated_at`` gets the body's ``ip_address``, or the service name
when it is null (``audit-columns.md`` line 60).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from pulseiq_agents.agents import diagnostics
from pulseiq_agents.api.request_context import RequestContext
from pulseiq_agents.api.security import Caller, services_of
from pulseiq_agents.platform.config import SERVICE_NAME
from pulseiq_agents.platform.run_context import RunContext

router = APIRouter(tags=["diagnostics"])

_UPDATED_AT_WIDTH = 50

JsonNumber = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class ModelCheckRequest(RequestContext):
    """Only the seven RequestContext fields: the check has no input of its own."""


class ModelCheckResponse(BaseModel):
    """The model check's figures. Never the model's reply."""

    model_config = ConfigDict(extra="forbid")

    model_name: str = Field(description="The model that was called.")
    duration_ms: int = Field(description="How long the model call took, in milliseconds.")
    input_token_count: int
    output_token_count: int
    model_cost_amount: JsonNumber = Field(description="Cost of the call in US dollars.")
    model_cost_currency_code: str = Field(description="ISO 4217 code of the cost: USD.")


def _problem(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/problem+json": {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}
        },
    }


@router.post(
    "/api/v1/diagnostics/model-check",
    operation_id="pulseiqAgentsModelCheck",
    summary="Check the AI model can be reached, and what one call costs.",
    response_model=ModelCheckResponse,
    responses={
        400: _problem("A request field is missing, malformed or not part of this request."),
        401: _problem("No sign-in token, or the token is not valid."),
        403: _problem(
            "The token is for another tenant than this installation's, or tenant_id or user_id "
            "in the body is not the signed-in user's."
        ),
        429: _problem("The daily AI cost limit is reached; no model call was made."),
        500: _problem("Unexpected error."),
        502: _problem(
            "The AI model could not be reached, timed out, or its reply could not be used."
        ),
        503: _problem("The AI provider rejected the model key."),
    },
)
async def model_check(
    body: ModelCheckRequest, principal: Caller, request: Request
) -> ModelCheckResponse:
    services = services_of(request)
    origin = (
        body.ip_address
        if body.ip_address and len(body.ip_address) <= _UPDATED_AT_WIDTH
        else SERVICE_NAME
    )
    context = RunContext(
        tenant_id=principal.tenant_id,
        company_code=body.company_code,
        branch_code=body.branch_code,
        acting_user=principal.user_id,
        caller_code="api",
        correlation_id=request.state.correlation_id,
        origin=origin,
        gateway=services.gateway,
    )
    output = await diagnostics.run(diagnostics.DiagnosticsInput(), context)
    return ModelCheckResponse.model_validate(output.model_dump())
