"""Cost of a model call from its token counts and the prices in configuration (US dollars)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from pulseiq_agents.platform.config import ModelPrice

CURRENCY_CODE = "USD"
_MILLION = Decimal(1_000_000)
_SIX_PLACES = Decimal("0.000001")


def call_cost(price: ModelPrice, input_tokens: int, output_tokens: int) -> Decimal:
    """Cost to six decimal places, the precision of ``model_cost_amount``.

    PydanticAI reports ``input_tokens`` including cached tokens (``usage.py``, ``UsageBase``), and
    every input token is priced at the full input price here, so the figure can only overstate the
    bill, never understate it.
    """
    cost = (
        Decimal(input_tokens) * price.input_per_million
        + Decimal(output_tokens) * price.output_per_million
    ) / _MILLION
    return cost.quantize(_SIX_PLACES, rounding=ROUND_HALF_UP)
