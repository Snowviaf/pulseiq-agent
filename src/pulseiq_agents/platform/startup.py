"""Start-up: build every service once, or refuse to start with a message that says what to fix."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

import httpx

from pulseiq_agents import __version__
from pulseiq_agents.platform.auth.jwks import JwksCache
from pulseiq_agents.platform.auth.tokens import TokenValidator
from pulseiq_agents.platform.clock import utc_now
from pulseiq_agents.platform.config import SETTINGS_FILE_NAME, load_settings
from pulseiq_agents.platform.crm import build_crm_client
from pulseiq_agents.platform.db.register import (
    RunRegister,
    SummaryRegister,
    check_database_at_start_up,
    open_store,
)
from pulseiq_agents.platform.errors import DatabaseStartupError
from pulseiq_agents.platform.gateway.gateway import ModelGateway, build_model
from pulseiq_agents.platform.logs import configure_logging
from pulseiq_agents.platform.purge import RetentionPurger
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
    """Load settings, decrypt every secret, check the database, and build the services.

    Raises :class:`~pulseiq_agents.platform.errors.StartupError` on any failure.
    """
    env = os.environ if environment is None else environment
    settings = load_settings(settings_file or Path.cwd() / SETTINGS_FILE_NAME, env)
    secrets = decrypt_secrets(settings, env)  # refuses to start if any secret fails
    configure_logging(settings.logging, to_file=log_to_file)
    telemetry = build_telemetry(settings.open_telemetry, __version__)
    try:
        store = open_store(settings.database.db_type, secrets.database_connection_string)
    except (
        ValueError
    ) as error:  # a connection string in the wrong format, or garbage from a wrong key
        raise DatabaseStartupError(f"Database:ConnectionString is not usable: {error}") from error
    check_database_at_start_up(store, settings.database.db_type)
    http_client = httpx.AsyncClient()
    jwks = JwksCache(settings.common_ux_service.base_url, http_client, utc_now)
    _log.info(
        "Started: configuration loaded, secrets decrypted, database checked",
        extra={"service_version": __version__, "db_type": settings.database.db_type},
    )
    register = RunRegister(store, settings.database.db_type)
    summaries = SummaryRegister(store)
    purger = RetentionPurger(register, settings.retention, utc_now, summaries)
    gateway = ModelGateway(
        settings.model,
        settings.tenant,
        build_model(settings.model, secrets.model_api_key),
        register,
        purger,
        telemetry.tracer,
        utc_now,
    )
    crm = (
        build_crm_client(settings.crm_service, http_client)
        if settings.call_summary.summaries_enabled
        else None
    )
    return Services(
        settings=settings,
        telemetry=telemetry,
        clock=utc_now,
        http_client=http_client,
        jwks=jwks,
        token_validator=TokenValidator(settings.jwt, jwks),
        run_register=register,
        summary_register=summaries,
        purger=purger,
        gateway=gateway,
        crm=crm,
    )
