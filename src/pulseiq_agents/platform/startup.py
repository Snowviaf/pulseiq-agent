"""Start-up: build every service once, or refuse to start with a message that says what to fix."""

from __future__ import annotations

import logging
from pathlib import Path

from pulseiq_agents import __version__
from pulseiq_agents.platform.config import load_settings_from_process
from pulseiq_agents.platform.logs import configure_logging
from pulseiq_agents.platform.services import Services
from pulseiq_agents.platform.telemetry import build_telemetry

_log = logging.getLogger(__name__)


def build_services(settings_file: Path | None) -> Services:
    """Load settings, configure logging and tracing.

    Raises :class:`~pulseiq_agents.platform.errors.StartupError` on any failure.
    """
    settings = load_settings_from_process(settings_file)
    configure_logging(settings.logging)
    telemetry = build_telemetry(settings.open_telemetry, __version__)
    _log.info("Configuration loaded", extra={"service_version": __version__})
    return Services(settings=settings, telemetry=telemetry)
