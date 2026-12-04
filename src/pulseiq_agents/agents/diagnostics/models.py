"""Input and output of the ``diagnostics`` agent."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class DiagnosticsInput(BaseModel):
    """The diagnostics agent needs no input: its prompt is fixed."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DiagnosticsOutput(BaseModel):
    """What one model check found. Never the model's reply."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_name: str = Field(description="The model that was called.")
    duration_ms: int = Field(description="How long the model call took, in milliseconds.")
    input_token_count: int
    output_token_count: int
    model_cost_amount: Decimal = Field(description="Cost of the call, six decimal places.")
    model_cost_currency_code: str = Field(description="ISO 4217 code of the cost: USD.")
