"""Shared test helpers. Unit tests need no network, no database and no model."""

from __future__ import annotations

import copy
import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pulseiq_agents.platform.config import Settings, load_settings
from pulseiq_agents.platform.logs import JsonLineFormatter

TEST_ISSUER = (
    "https://auth.nova.internal"  # the template value (Q6); real values are owed by DevOps
)
TEST_AUDIENCE = "nova-api"

BASE_SETTINGS: dict[str, Any] = {
    "Jwt": {"Issuer": TEST_ISSUER, "Audience": TEST_AUDIENCE},
    "CommonUxService": {"BaseUrl": "http://commonux.test"},
    "Cors": {"AllowedOrigins": ["http://localhost:5173", "http://localhost:8080"]},
    "Database": {"DbType": "Postgres", "ConnectionString": "encrypted-placeholder"},
    "Model": {
        "Provider": "anthropic",
        "Name": "claude-opus-5-5",
        "ApiKey": "encrypted-placeholder",
        "TimeoutSeconds": 30,
        "DailyCostLimit": 5,
        "Prices": [{"Model": "claude-opus-5-5", "InputPerMillion": 4, "OutputPerMillion": 20}],
    },
    "ServiceIdentity": {"TenantId": "STUK", "CompanyCode": "STUK", "BranchCode": "UK"},
    "Logging": {"Directory": "logs"},
}


def settings_document(**section_overrides: dict[str, Any]) -> dict[str, Any]:
    """A copy of :data:`BASE_SETTINGS` with whole sections merged over it."""
    document = copy.deepcopy(BASE_SETTINGS)
    for section, values in section_overrides.items():
        document.setdefault(section, {}).update(values)
    return document


def write_settings(directory: Path, document: dict[str, Any]) -> Path:
    path = directory / "appsettings.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings(write_settings(tmp_path, settings_document()), {})


@pytest.fixture
def captured_logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLineFormatter())
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    library_levels = {}
    for name in ("httpx", "httpcore", "anthropic", "pydantic_ai"):
        library_levels[name] = logging.getLogger(name).level
        logging.getLogger(name).setLevel(logging.DEBUG)
    yield stream
    root.removeHandler(handler)
    root.setLevel(previous_level)
    for name, level in library_levels.items():
        logging.getLogger(name).setLevel(level)
