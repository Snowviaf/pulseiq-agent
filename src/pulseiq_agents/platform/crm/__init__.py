"""The two Nova.CRM.Api reads the call summary needs: one interface, a live and a fake client.

The switch between them is configuration only (``CrmService:Mode``), as the technical notes
v0.4, section 2, ask.
"""

from __future__ import annotations

import logging

import httpx

from pulseiq_agents.platform.config import CrmServiceSettings
from pulseiq_agents.platform.crm.fake import FakeCrmClient, demo_client
from pulseiq_agents.platform.crm.live import LiveCrmClient
from pulseiq_agents.platform.crm.models import (
    CrmCaller,
    CrmClient,
    CrmError,
    CrmNotFoundError,
    CrmRangeRefusedError,
    CrmTokenRefusedError,
    CrmTooManyRequestsError,
    CrmUnavailableError,
    MyCall,
    MyCalls,
    MyCallTranscript,
)
from pulseiq_agents.platform.errors import ConfigurationError

__all__ = [
    "CrmCaller",
    "CrmClient",
    "CrmError",
    "CrmNotFoundError",
    "CrmRangeRefusedError",
    "CrmTokenRefusedError",
    "CrmTooManyRequestsError",
    "CrmUnavailableError",
    "FakeCrmClient",
    "LiveCrmClient",
    "MyCall",
    "MyCallTranscript",
    "MyCalls",
    "build_crm_client",
]

_log = logging.getLogger(__name__)


def build_crm_client(settings: CrmServiceSettings, http_client: httpx.AsyncClient) -> CrmClient:
    """The client the settings ask for. ``Live`` without ``BaseUrl`` refuses to start."""
    if settings.mode == "Fake":
        _log.warning("CrmService:Mode is Fake: My calls shows made-up calls, not Nova.CRM.Api's")
        return demo_client()
    if settings.base_url is None:
        raise ConfigurationError(
            "CrmService:BaseUrl is required when call summaries are switched on and "
            "CrmService:Mode is Live (Nova.CRM.Api over loopback HTTP: 6204 on a staging box, "
            "6104 on live, 5104 locally)"
        )
    return LiveCrmClient(settings.base_url, http_client, settings.timeout_seconds)
