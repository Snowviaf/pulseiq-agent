"""The spec FastAPI generates matches the hand-written contract (self-verify line 3, second half).

The contract references the shared Nova components (``_shared/nova-common.yaml``) in the
novadhruv repository. Its folder is ``NOVADHRUV_OPENAPI_DIR``, or by default
``../Nova/dotnet/novadhruv/openapi`` beside this repository, as checked out on the team's machines.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings
from tests.contract_summary import (
    differences,
    load_yaml,
    summarise,
    without_not_built_yet,
)
from tests.support import make_services

REPOSITORY = Path(__file__).parent.parent
CONTRACT = REPOSITORY / "contract" / "openapi-pulseiq-agents.yaml"
NOVADHRUV_OPENAPI = Path(
    os.environ.get(
        "NOVADHRUV_OPENAPI_DIR", REPOSITORY.parent / "Nova" / "dotnet" / "novadhruv" / "openapi"
    )
)
SHARED = NOVADHRUV_OPENAPI / "_shared" / "nova-common.yaml"

needs_shared = pytest.mark.skipif(
    not SHARED.exists(), reason=f"not run: shared Nova components not found at {SHARED}"
)


def _generated(settings: Settings) -> dict[str, Any]:
    return create_app(make_services(settings)).openapi()


@needs_shared
def test_generated_spec_matches_the_contract(settings: Settings) -> None:
    shared = load_yaml(SHARED)
    generated = summarise(_generated(settings), None)
    contract, problems = without_not_built_yet(summarise(load_yaml(CONTRACT), shared), generated)

    assert problems + differences(contract, generated) == []


@needs_shared
def test_an_operation_cannot_stay_on_the_not_built_yet_list_once_built(settings: Settings) -> None:
    """Guard: a route that exists while still listed as not built is reported."""
    shared = load_yaml(SHARED)
    contract = summarise(load_yaml(CONTRACT), shared)
    generated = summarise(_generated(settings), None)
    listed = "POST /api/v1/call-summary/calls/status"
    assert listed in generated  # built

    _, problems = without_not_built_yet(contract, generated, frozenset({listed}))

    assert problems == [f"/{listed}: listed as not built yet, but the route exists"]


@needs_shared
def test_the_comparison_can_fail(settings: Settings) -> None:
    """Guard against a comparison that passes whatever it is given."""
    shared = load_yaml(SHARED)
    contract_document = load_yaml(CONTRACT)
    operation = contract_document["paths"]["/api/v1/diagnostics/model-check"]["post"]
    operation["operationId"] = "somethingElse"
    del operation["responses"]["429"]
    contract_document["components"]["schemas"]["ModelCheckResponse"]["properties"]["extra"] = {
        "type": "string"
    }

    found = differences(summarise(contract_document, shared), summarise(_generated(settings), None))

    joined = "\n".join(found)
    assert "operationId" in joined
    assert "/responses/429" in joined
    assert "extra" in joined


def test_the_generated_spec_has_no_fastapi_422_and_every_response_names_the_correlation_header(
    settings: Settings,
) -> None:
    document = _generated(settings)

    for path_item in document["paths"].values():
        for operation in path_item.values():
            assert "422" not in operation["responses"]
            for response in operation["responses"].values():
                assert "X-Correlation-ID" in response["headers"]
    assert "HTTPValidationError" not in document["components"]["schemas"]


def test_the_only_get_routes_are_the_health_checks(settings: Settings) -> None:
    document = _generated(settings)

    gets = sorted(path for path, item in document["paths"].items() if "get" in item)
    assert gets == ["/health", "/health/db"]
    assert all(
        not path.startswith("/api/v1") or set(item) == {"post"}
        for path, item in document["paths"].items()
    )
