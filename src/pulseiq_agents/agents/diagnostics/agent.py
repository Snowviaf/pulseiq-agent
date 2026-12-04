"""The ``diagnostics`` reference agent: sends a fixed, harmless prompt and reports what the call
took. It proves the path from a caller through the gateway to the model and the run register.

Two callers use it, with no change to this code: the API (``POST /api/v1/diagnostics/model-check``,
caller ``api``) and the command line (``pulseiq-agents run diagnostics``, caller ``job``).
"""

from __future__ import annotations

from pulseiq_agents.agents.base import AgentDefinition
from pulseiq_agents.agents.diagnostics.models import DiagnosticsInput, DiagnosticsOutput
from pulseiq_agents.platform.run_context import ModelCall, RunContext

DEFINITION = AgentDefinition(
    code="diagnostics",
    version="1.0.0",
    prompt_version="v1",
    package="pulseiq_agents.agents.diagnostics",
)

_MAX_OUTPUT_TOKENS = 1024  # room for the model's own thinking before the one-word reply


async def run(agent_input: DiagnosticsInput, context: RunContext) -> DiagnosticsOutput:
    """Make one model call and report the model, time, tokens and cost."""
    del agent_input  # no input: the prompt is fixed
    result = await context.gateway.call(
        ModelCall(
            ai_agent_code=DEFINITION.code,
            ai_agent_version=DEFINITION.version,
            prompt_version=DEFINITION.prompt_version,
            instructions=DEFINITION.prompt("instructions.md"),
            user_prompt=DEFINITION.prompt("user.md"),
            max_output_tokens=_MAX_OUTPUT_TOKENS,
            effort="low",
        ),
        context,
    )
    return DiagnosticsOutput(
        model_name=result.model_name,
        duration_ms=result.duration_ms,
        input_token_count=result.input_token_count,
        output_token_count=result.output_token_count,
        model_cost_amount=result.model_cost_amount,
        model_cost_currency_code=result.model_cost_currency_code,
    )
