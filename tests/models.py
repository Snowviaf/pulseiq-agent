"""Stand-in models built with PydanticAI's own FunctionModel: no network, no key.

Each records the prompts it was sent, so tests can check what reached "the model" and prove that
none of it reached the logs, traces or the database.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

MODEL_NAME = "claude-opus-5-5"
REPLY_TEXT = "OK-REPLY-MARKER-7f3a"  # distinctive, so a leak into logs or traces is easy to find


@dataclass
class ScriptedModel:
    """Answers with a fixed response, raises a fixed error, or sleeps first."""

    reply: str = REPLY_TEXT
    finish_reason: str | None = "stop"
    input_tokens: int = 21
    output_tokens: int = 3
    error: Exception | None = None
    delay_seconds: float = 0.0
    calls: int = 0
    seen: list[list[ModelMessage]] = field(default_factory=list)

    async def respond(self, messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        self.calls += 1
        self.seen.append(messages)
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.error is not None:
            raise self.error
        parts = [TextPart(self.reply)] if self.reply else []
        return ModelResponse(
            parts=parts,
            usage=RequestUsage(input_tokens=self.input_tokens, output_tokens=self.output_tokens),
            model_name=MODEL_NAME,
            finish_reason=self.finish_reason,  # type: ignore[arg-type]
        )

    def model(self) -> FunctionModel:
        return FunctionModel(self.respond, model_name=MODEL_NAME)
