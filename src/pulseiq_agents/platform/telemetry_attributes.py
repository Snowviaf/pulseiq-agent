"""Every span attribute name this service writes, in one place.

The ``gen_ai.*`` and ``error.type`` names are copied from the installed
``opentelemetry-semantic-conventions`` package (0.66b3), files
``opentelemetry/semconv/_incubating/attributes/gen_ai_attributes.py`` and
``opentelemetry/semconv/attributes/error_attributes.py``. They are copied rather than imported
because the GenAI names live in an ``_incubating`` (private, unstable) module. ``gen_ai.system`` is
deprecated there in favour of ``gen_ai.provider.name``, so it is not used.

Privacy: only sizes, timings, model names, cost and ids. The GenAI conventions also define
attributes for prompt and reply content (``gen_ai.input.messages`` and similar). This service never
writes them.
"""

from typing import Final

# OpenTelemetry semantic conventions
GEN_AI_OPERATION_NAME: Final = "gen_ai.operation.name"
GEN_AI_PROVIDER_NAME: Final = "gen_ai.provider.name"
GEN_AI_REQUEST_MODEL: Final = "gen_ai.request.model"
GEN_AI_REQUEST_MAX_TOKENS: Final = "gen_ai.request.max_tokens"
GEN_AI_RESPONSE_MODEL: Final = "gen_ai.response.model"
GEN_AI_RESPONSE_FINISH_REASONS: Final = "gen_ai.response.finish_reasons"
GEN_AI_USAGE_INPUT_TOKENS: Final = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS: Final = "gen_ai.usage.output_tokens"
ERROR_TYPE: Final = "error.type"

GEN_AI_OPERATION_CHAT: Final = "chat"

# This service's own attributes
PULSEIQ_AGENT_CODE: Final = "pulseiq.agent.code"
PULSEIQ_AGENT_VERSION: Final = "pulseiq.agent.version"
PULSEIQ_PROMPT_VERSION: Final = "pulseiq.prompt.version"
PULSEIQ_CALLER_CODE: Final = "pulseiq.caller.code"
PULSEIQ_COST_USD: Final = "pulseiq.cost.usd"
PULSEIQ_FAILURE_CLASS: Final = "pulseiq.failure.class"
PULSEIQ_CORRELATION_ID: Final = "pulseiq.correlation_id"
PULSEIQ_DURATION_MS: Final = "pulseiq.duration_ms"

# HTTP server spans (stable OpenTelemetry HTTP conventions)
HTTP_REQUEST_METHOD: Final = "http.request.method"
HTTP_ROUTE: Final = "http.route"
HTTP_RESPONSE_STATUS_CODE: Final = "http.response.status_code"
