from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pulseiq_agents.platform.config import load_settings
from pulseiq_agents.platform.errors import ConfigurationError
from tests.conftest import settings_document, write_settings


def test_reads_the_file_and_applies_defaults(tmp_path: Path) -> None:
    settings = load_settings(write_settings(tmp_path, settings_document()), {})

    assert settings.jwt.issuer == "https://auth.nova.internal"
    assert settings.jwt.clock_skew_seconds == 300
    assert settings.jwt.min_remaining_lifetime_minutes == 10
    assert settings.retention.run_days == 400
    assert settings.tenant.time_zone_id == "Europe/London"
    assert settings.cors.allowed_origin_suffixes == (
        "lovable.app",
        "lovableproject.com",
        "novadhruv.com",
    )
    assert settings.model.price().input_per_million == Decimal(4)


def test_environment_overrides_the_file_ignoring_case(tmp_path: Path) -> None:
    path = write_settings(tmp_path, settings_document())
    environment = {
        "JWT__CLOCKSKEWSECONDS": "60",
        "Model__DailyCostLimit": "0",
        "Cors__AllowedOrigins__1": "https://obf.example.com",
        "PATH": "ignored because it has no double underscore section",
        "Unrelated__Key": "ignored because Unrelated is not a section",
    }

    settings = load_settings(path, environment)

    assert settings.jwt.clock_skew_seconds == 60
    assert settings.model.daily_cost_limit == Decimal(0)
    assert settings.cors.allowed_origins == ("http://localhost:5173", "https://obf.example.com")


def test_comment_keys_are_ignored(tmp_path: Path) -> None:
    document = settings_document(Jwt={"_comment_Issuer": "from CommonUX"})
    document["_comment_Jwt"] = "annotation, as in the .NET files"

    settings = load_settings(write_settings(tmp_path, document), {})

    assert settings.jwt.audience == "nova-api"


@pytest.mark.parametrize(
    "section", ["Jwt", "Database", "Model", "ServiceIdentity", "CommonUxService"]
)
def test_missing_required_section_refuses_to_start(tmp_path: Path, section: str) -> None:
    document = settings_document()
    del document[section]

    with pytest.raises(ConfigurationError, match=section.lower()):
        load_settings(write_settings(tmp_path, document), {})


def test_issuer_and_audience_have_no_default(tmp_path: Path) -> None:
    document = settings_document()
    document["Jwt"] = {"Issuer": "https://auth.nova.internal"}

    with pytest.raises(ConfigurationError, match="jwt:audience"):
        load_settings(write_settings(tmp_path, document), {})


def test_unknown_key_refuses_to_start(tmp_path: Path) -> None:
    document = settings_document(Jwt={"ClockSkewSecond": 5})  # typing mistake

    with pytest.raises(ConfigurationError, match="clockskewsecond"):
        load_settings(write_settings(tmp_path, document), {})


def test_both_cors_lists_empty_refuses_to_start(tmp_path: Path) -> None:
    document = settings_document(Cors={"AllowedOrigins": [], "AllowedOriginSuffixes": []})

    with pytest.raises(ConfigurationError, match="both empty"):
        load_settings(write_settings(tmp_path, document), {})


def test_configured_model_must_have_a_price(tmp_path: Path) -> None:
    document = settings_document()
    document["Model"]["Name"] = "some-other-model"

    with pytest.raises(ConfigurationError, match="no entry for the configured model"):
        load_settings(write_settings(tmp_path, document), {})


def test_unknown_time_zone_refuses_to_start(tmp_path: Path) -> None:
    document = settings_document(Tenant={"TimeZoneId": "Europe/Nowhere"})

    with pytest.raises(ConfigurationError, match="not a known IANA time zone"):
        load_settings(write_settings(tmp_path, document), {})


def test_https_port_is_refused_until_https_is_built(tmp_path: Path) -> None:
    document = settings_document(Server={"HttpsPort": 5220})

    with pytest.raises(ConfigurationError, match="HTTPS is not built"):
        load_settings(write_settings(tmp_path, document), {})


def test_missing_file_refuses_to_start(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        load_settings(tmp_path / "appsettings.json", {})


def test_the_shipped_settings_template_loads() -> None:
    template = Path(__file__).parent.parent / "appsettings.template.json"

    settings = load_settings(template, {})

    assert settings.server.http_port == 5120
    assert settings.open_telemetry.otlp_endpoint == ""
