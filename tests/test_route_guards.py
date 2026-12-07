"""Every /api/v1 route goes through ``caller`` (expert ruling X52).

``caller`` is where the token's tenant is checked against the installation's (X50) and the body's
tenant and user against the token. A route that depended on ``signed_in`` alone would skip both,
so this test fails if any /api/v1 route does not have ``caller`` somewhere in its dependencies.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi.dependencies.models import Dependant
from fastapi.routing import RouteContext, iter_route_contexts

from pulseiq_agents.api.app import create_app
from pulseiq_agents.api.security import caller
from pulseiq_agents.platform.config import Settings
from tests.support import make_services

API_PREFIX = "/api/v1/"


def _calls(dependant: Dependant) -> Iterator[object]:
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _calls(dependency)


def _api_routes(settings: Settings) -> list[RouteContext]:
    """Every effective route with its full path, as FastAPI's own OpenAPI builder walks them
    (``fastapi/openapi/utils.py``): FastAPI 0.165 keeps an included router as one entry of
    ``app.routes``, so ``app.routes`` alone does not list the routes inside it."""
    app = create_app(make_services(settings))
    return [
        route
        for route in iter_route_contexts(app.routes)
        if route.path is not None and route.path.startswith(API_PREFIX)
    ]


def test_every_api_route_depends_on_caller(settings: Settings) -> None:
    routes = _api_routes(settings)

    assert routes, "no /api/v1 routes found: the test would pass on nothing"
    unguarded = [
        f"{sorted(route.methods or [])} {route.path}"
        for route in routes
        if caller not in set(_calls(route.dependant))
    ]
    assert unguarded == [], f"/api/v1 routes without the caller check: {unguarded}"
