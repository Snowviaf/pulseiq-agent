"""What every agent run carries: who it is for, who called, and the one way to reach a model.

Agents receive a :class:`RunContext` and never import FastAPI, another agent, or a provider library.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from pulseiq_agents.platform.db.interface import CallerCode

Effort = Literal["low", "medium", "high"]

JOB_USER_CODE = "AICALLPIPE"
"""Written in ``created_by`` and ``updated_by`` by scheduled programs (no signed-in user)."""


@dataclass(frozen=True)
class ModelCall:
    """One request to the model, as an agent asks for it. The text is never logged or stored."""

    ai_agent_code: str
    ai_agent_version: str
    prompt_version: str
    instructions: str
    user_prompt: str
    max_output_tokens: int
    effort: Effort | None = None


@dataclass(frozen=True)
class ModelResult:
    """A usable reply and what the call cost. ``text`` goes back to the agent only."""

    run_id: UUID
    text: str
    model_name: str
    input_token_count: int
    output_token_count: int
    model_cost_amount: Decimal
    model_cost_currency_code: str
    duration_ms: int


class ModelGatewayPort(Protocol):
    """The model gateway as agents see it."""

    async def call(self, call: ModelCall, context: RunContext) -> ModelResult:
        """Call the model, record the run, and return a usable reply or raise a classified error."""
        ...


@dataclass(frozen=True)
class RunContext:
    """The tenant context, acting user, caller and correlation id of one agent run.

    * For the API, ``tenant_id`` and ``acting_user`` come from the token; ``company_code`` and
      ``branch_code`` from the request body; ``origin`` is the caller's IP from the body, or the
      service name when it has none (``audit-columns.md`` line 60).
    * For a scheduled program, the tenant context comes from ``ServiceIdentity`` in configuration,
      ``acting_user`` is the fixed user code ``AICALLPIPE`` and ``origin`` is the service name.
    """

    tenant_id: str
    company_code: str
    branch_code: str
    acting_user: str
    caller_code: CallerCode
    correlation_id: str
    origin: str
    gateway: ModelGatewayPort
