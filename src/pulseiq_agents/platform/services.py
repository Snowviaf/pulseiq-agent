"""Everything start-up builds, handed to the API and the command line in one object."""

from __future__ import annotations

from dataclasses import dataclass

from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.telemetry import Telemetry


@dataclass(frozen=True)
class Services:
    """Built once by :mod:`pulseiq_agents.platform.startup`."""

    settings: Settings
    telemetry: Telemetry
