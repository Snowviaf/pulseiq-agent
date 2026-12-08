"""Builds the FastAPI application from services that start-up has already made.

No route reads configuration or makes a connection itself: everything arrives in
:class:`~pulseiq_agents.platform.services.Services`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

from fastapi import FastAPI

from pulseiq_agents import __version__
from pulseiq_agents.api.background import BackgroundSummaries
from pulseiq_agents.api.cors import NovaCorsMiddleware, OriginPolicy
from pulseiq_agents.api.envelope import RequestEnvelopeMiddleware
from pulseiq_agents.api.openapi import install_openapi
from pulseiq_agents.api.poll_record import PollRecord
from pulseiq_agents.api.problems import install_problem_handlers
from pulseiq_agents.api.routes import call_summary, diagnostics, health, health_db
from pulseiq_agents.platform.services import Services


def create_app(services: Services) -> FastAPI:
    """The application. ``/docs``, ``/redoc`` and ``/openapi.json`` are switched off: the only
    GET routes are the health checks, and the contract is the hand-written OpenAPI file."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await services.jwks.refresh()  # a failure only warns: CommonUX may start after us
        services.purger.start_if_due()  # the start-up purge, on its own thread
        yield
        # Summaries in progress are cancelled first: their claims time out (X71).
        await background.shutdown()
        await services.close()

    app = FastAPI(
        lifespan=lifespan,
        title="pulseiq-agents",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.services = services
    summary_settings = services.settings.call_summary
    background = BackgroundSummaries(summary_settings.max_running_summaries)
    app.state.background_summaries = background
    app.state.poll_record = PollRecord(
        timedelta(minutes=summary_settings.poll_window_minutes),
        summary_settings.poll_record_size,
        services.clock,
    )
    install_problem_handlers(app)
    install_openapi(app)
    app.include_router(health.router)
    app.include_router(health_db.router)
    app.include_router(diagnostics.router)
    app.include_router(call_summary.router)

    # Added last is outermost: the envelope wraps CORS, so a preflight also gets a correlation id.
    app.add_middleware(
        NovaCorsMiddleware,
        policy=OriginPolicy(
            services.settings.cors.allowed_origins, services.settings.cors.allowed_origin_suffixes
        ),
    )
    app.add_middleware(RequestEnvelopeMiddleware, tracer=services.telemetry.tracer)
    return app


def generated_openapi(app: FastAPI) -> dict[str, Any]:
    """The OpenAPI document FastAPI builds from the routes, for comparison with the contract."""
    return app.openapi()
