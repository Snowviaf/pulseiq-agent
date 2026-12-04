"""Start-up: build every service once, or refuse to start with a message that says what to fix."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

from pulseiq_agents import __version__
from pulseiq_agents.platform.config import SETTINGS_FILE_NAME, load_settings
from pulseiq_agents.platform.logs import configure_logging
from pulseiq_agents.platform.secrets import decrypt_secrets
from pulseiq_agents.platform.services import Services
from pulseiq_agents.platform.telemetry import build_telemetry

_log = logging.getLogger(__name__)


def build_services(
    settings_file: Path | None,
    environment: Mapping[str, str] | None = None,
    *,
    log_to_file: bool = True,
) -> Services:
    """Load settings, decrypt every secret, configure logging and tracing.

    Raises :class:`~pulseiq_agents.platform.errors.StartupError` on any failure.
    """
    env = os.environ if environment is None else environment
    settings = load_settings(settings_file or Path.cwd() / SETTINGS_FILE_NAME, env)
    secrets = decrypt_secrets(settings, env)  # refuses to start if any secret fails
    configure_logging(settings.logging, to_file=log_to_file)
    telemetry = build_telemetry(settings.open_telemetry, __version__)
    _log.info("Configuration loaded and secrets decrypted", extra={"service_version": __version__})
    del secrets  # used by the database and the model gateway from task 5 on
    return Services(settings=settings, telemetry=telemetry)
