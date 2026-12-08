"""Everything start-up builds, handed to the API and the command line in one object."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from pulseiq_agents.platform.auth.jwks import JwksCache
from pulseiq_agents.platform.auth.tokens import TokenValidator
from pulseiq_agents.platform.clock import Clock
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.crm import CrmClient
from pulseiq_agents.platform.db.register import RunRegister, SummaryRegister
from pulseiq_agents.platform.gateway.gateway import ModelGateway
from pulseiq_agents.platform.purge import RetentionPurger
from pulseiq_agents.platform.telemetry import Telemetry


@dataclass(frozen=True)
class Services:
    """Built once by :mod:`pulseiq_agents.platform.startup`."""

    settings: Settings
    telemetry: Telemetry
    clock: Clock
    http_client: httpx.AsyncClient
    jwks: JwksCache
    token_validator: TokenValidator
    run_register: RunRegister
    summary_register: SummaryRegister
    purger: RetentionPurger
    gateway: ModelGateway
    crm: CrmClient | None = None
    """Nova.CRM.Api's two reads; None while call summaries are switched off."""

    async def close(self) -> None:
        """Release connections at shut-down."""
        await self.http_client.aclose()
        self.telemetry.shutdown()
