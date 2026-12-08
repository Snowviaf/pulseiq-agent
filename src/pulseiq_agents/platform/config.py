"""Configuration: read once at start-up, validated, then passed in. Never read again.

The layout copies the .NET services so DevOps meet nothing new
(`service-ports-and-internal-urls.md`, lines 63-71):

1. ``appsettings.json`` beside the service, then
2. environment variables named ``Section__Key`` (``Section__List__0`` for a list item),
   which win over the file.

Keys are matched without regard to case, as .NET configuration does. A key this service does
not know is an error, so a typing mistake stops the service instead of being ignored. Keys that
start with ``_comment`` are ignored, so DevOps can annotate the file as they do the .NET ones.

Values marked "encrypted" are Nova-cipher text; they are decrypted at start-up by
:mod:`pulseiq_agents.platform.secrets`, never here.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from pulseiq_agents.platform.errors import ConfigurationError

SETTINGS_FILE_NAME = "appsettings.json"
SERVICE_NAME = "pulseiq-agents"
"""Written in ``updated_at`` for job rows, and the OpenTelemetry service name."""


def _alias(field_name: str) -> str:
    """The configuration key for a field: ``clock_skew_seconds`` is ``ClockSkewSeconds``.

    Keys are compared in lower case, so the alias is the field name without underscores.
    """
    return field_name.replace("_", "")


class _Section(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        alias_generator=_alias,
        populate_by_name=True,  # code may also use field names; files use the keys
    )


class JwtSettings(_Section):
    """``Jwt``. Issuer and audience have no default: the service refuses to start without them."""

    issuer: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    clock_skew_seconds: int = Field(default=300, ge=0, le=3600)
    """Tolerance on expiry and not-before. 300 matches the .NET default, so a token another
    Nova service accepts is accepted here too."""
    min_remaining_lifetime_minutes: int = Field(default=10, ge=0, le=1440)
    """Used by the token-lifetime helper before long work."""


class CommonUxServiceSettings(_Section):
    """``CommonUxService``. The key already in the ports register (row: Nova.Bookings.Api)."""

    base_url: str = Field(min_length=1)

    @field_validator("base_url")
    @classmethod
    def _must_be_http(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")


class CrmServiceSettings(_Section):
    """``CrmService``: Nova.CRM.Api, for the call summary's two reads (CRM contract 0.6.1).

    ``Mode`` ``Live`` calls ``BaseUrl``; ``Fake`` answers made-up calls from memory, for a
    developer's machine or a mock box (technical notes v0.4, section 2). ``BaseUrl`` is needed
    only in ``Live`` mode when call summaries are switched on; the key follows the ports
    register's ``<Service>:BaseUrl`` form (``service-ports-and-internal-urls.md``, "Adding a hop").
    """

    mode: Literal["Live", "Fake"] = "Live"
    base_url: str | None = None
    timeout_seconds: float = Field(default=15, gt=0, le=120)

    @field_validator("base_url")
    @classmethod
    def _must_be_http(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")


class CorsSettings(_Section):
    """``Cors``. Exact origins plus https origins under the listed domains."""

    allowed_origins: tuple[str, ...] = ()
    allowed_origin_suffixes: tuple[str, ...] = (
        "lovable.app",
        "lovableproject.com",
        "novadhruv.com",
    )

    @model_validator(mode="after")
    def _not_both_empty(self) -> Self:
        if not self.allowed_origins and not self.allowed_origin_suffixes:
            raise ValueError("Cors:AllowedOrigins and Cors:AllowedOriginSuffixes are both empty")
        return self


DbType = Literal["MsSql", "Postgres", "MariaDb"]
"""The same names as the .NET ``Database:DbType`` setting."""


class DatabaseSettings(_Section):
    """``Database``. The connection string is encrypted, in the Python driver's own format."""

    db_type: DbType
    connection_string: str = Field(min_length=1)


class ModelPrice(_Section):
    """One entry of ``Model:Prices``: US dollars per million tokens."""

    model: str = Field(min_length=1)
    input_per_million: Decimal = Field(ge=0)
    output_per_million: Decimal = Field(ge=0)


class ModelSettings(_Section):
    """``Model``. The model key is encrypted."""

    provider: Literal["anthropic"]
    name: str = Field(default="claude-opus-5-5", min_length=1)
    api_key: str = Field(min_length=1)
    timeout_seconds: float = Field(default=60, gt=0, le=600)
    daily_cost_limit: Decimal = Field(ge=0)
    """US dollars per tenant day. Zero refuses every call."""
    prices: tuple[ModelPrice, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _configured_model_has_a_price(self) -> Self:
        if not any(price.model == self.name for price in self.prices):
            raise ValueError(f"Model:Prices has no entry for the configured model '{self.name}'")
        return self

    def price(self) -> ModelPrice:
        """The price entry for the configured model."""
        return next(price for price in self.prices if price.model == self.name)


class ServiceIdentitySettings(_Section):
    """``ServiceIdentity``: the tenant context of a scheduled program (no signed-in user)."""

    tenant_id: str = Field(min_length=1, max_length=10)
    company_code: str = Field(min_length=1, max_length=10)
    branch_code: str = Field(min_length=1, max_length=10)


class TenantSettings(_Section):
    """``Tenant``. The tenant's day, as ``datetime-design.md`` lines 42-47 define it."""

    time_zone_id: str = "Europe/London"

    @field_validator("time_zone_id")
    @classmethod
    def _must_be_a_known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"'{value}' is not a known IANA time zone") from error
        return value


class RetentionSettings(_Section):
    """``Retention``. ``RunDays`` for ``pulseiq_agents_run``; ``SummaryDays`` for
    ``pulseiq_agents_summary``, counted from a row's last change. Zero or less purges nothing.

    ``SummaryDays`` defaults to 0, never purge (expert ruling X62), until the DBA's count of a
    year's transcripts at STUK says whether summaries fit the SQL Express limit.
    """

    run_days: int = 400
    summary_days: int = 0
    purge_batch_size: int = Field(default=1000, ge=1, le=4000)


class LoggingSettings(_Section):
    """``Logging``: rotating JSON-lines files."""

    directory: str = "logs"
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    max_file_megabytes: int = Field(default=20, ge=1, le=1024)
    file_count: int = Field(default=10, ge=1, le=100)


class OpenTelemetrySettings(_Section):
    """``OpenTelemetry``. No endpoint means tracing is off."""

    otlp_endpoint: str | None = None


class ServerSettings(_Section):
    """``Server``: the listeners. S0 serves HTTP only; HTTPS is held (Stage 0 reply, 3.2)."""

    host: str = "0.0.0.0"  # noqa: S104 - a Nova service listens on every interface, like Kestrel's 0.0.0.0
    http_port: int = Field(default=5120, ge=1, le=65535)
    https_port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("https_port")
    @classmethod
    def _https_not_built_yet(cls, value: int | None) -> int | None:
        if value is not None:
            raise ValueError("HTTPS is not built in this version; leave Server:HttpsPort unset")
        return value


class CallSummarySettings(_Section):
    """``CallSummary``: the My calls screen and Agent 1 (technical notes v0.4, section 10).

    Off by default: a box without the S1 database script and the CRM reads keeps working.
    """

    summaries_enabled: bool = False
    default_range_days: int = Field(default=7, ge=1, le=366)
    max_range_days: int = Field(default=31, ge=1, le=366)
    default_page_size: int = Field(default=25, ge=1, le=500)
    in_progress_refresh_seconds: int = Field(default=20, ge=5, le=3600)
    poll_window_minutes: int = Field(default=30, ge=1, le=1440)
    """How long a user may poll a call they opened or started (X58)."""
    poll_record_size: int = Field(default=10_000, ge=100, le=1_000_000)
    """At most this many (user, call) entries are remembered for polling; the oldest go first."""
    claim_timeout_minutes: int = Field(default=10, ge=1, le=1440)
    job_attempts: int = Field(default=3, ge=1, le=20)
    """The pipeline command answers "failed, retryable" below this many attempts (X64)."""
    short_call_words: int = Field(default=40, ge=0, le=10_000)
    max_running_summaries: int = Field(default=4, ge=1, le=64)
    """Summarise now: at most this many summaries run at once in the service (X71)."""
    section_titles: dict[str, str] = Field(default_factory=dict)
    """Section code to title. A code not listed shows the release's default title."""
    golden_set_folder: str | None = None
    """The golden set's folder on STUK, for ``pulseiq-agents golden-set`` (X72)."""
    company_name: str | None = Field(default=None, max_length=100)
    """The installation's company name, as it should be spelled in headlines and items even when
    a transcript misspells it (X86). Quotes are never changed. Blank means not set."""

    @field_validator("company_name")
    @classmethod
    def _one_plain_line(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if any(not character.isprintable() for character in value):
            raise ValueError("CompanyName must be one line of plain text")
        return value.strip()

    @model_validator(mode="after")
    def _ranges_agree(self) -> Self:
        if self.default_range_days > self.max_range_days:
            raise ValueError("DefaultRangeDays may not exceed MaxRangeDays")
        return self


class Settings(_Section):
    """All configuration of the service."""

    jwt: JwtSettings
    common_ux_service: CommonUxServiceSettings
    crm_service: CrmServiceSettings = CrmServiceSettings()
    cors: CorsSettings
    database: DatabaseSettings
    model: ModelSettings
    service_identity: ServiceIdentitySettings
    call_summary: CallSummarySettings = CallSummarySettings()
    tenant: TenantSettings = TenantSettings()
    retention: RetentionSettings = RetentionSettings()
    logging: LoggingSettings = LoggingSettings()
    open_telemetry: OpenTelemetrySettings = OpenTelemetrySettings()
    server: ServerSettings = ServerSettings()

    @model_validator(mode="after")
    def _call_summary_can_run(self) -> Self:
        """With summaries on: a claim must outlive one model call (X71), and Live mode needs
        Nova.CRM.Api's address."""
        if not self.call_summary.summaries_enabled:
            return self
        claim_seconds = self.call_summary.claim_timeout_minutes * 60
        if claim_seconds <= self.model.timeout_seconds + 60:
            raise ValueError(
                f"CallSummary:ClaimTimeoutMinutes ({self.call_summary.claim_timeout_minutes}) must "
                f"be more than Model:TimeoutSeconds ({self.model.timeout_seconds:g}) plus 60 "
                "seconds, or a summary still running could be claimed a second time"
            )
        if self.crm_service.mode == "Live" and self.crm_service.base_url is None:
            raise ValueError(
                "CrmService:BaseUrl is required when CallSummary:SummariesEnabled is true and "
                "CrmService:Mode is Live"
            )
        return self


def load_settings(settings_file: Path, environment: Mapping[str, str]) -> Settings:
    """Read the file, apply the environment over it, and validate.

    Raises :class:`ConfigurationError` naming every problem found.
    """
    merged = _read_file(settings_file)
    section_names = {_alias(name) for name in Settings.model_fields}
    for name, value in environment.items():
        parts = name.lower().split("__")
        if len(parts) >= 2 and parts[0] in section_names:
            _set_path(merged, parts, value)
    try:
        return Settings.model_validate(_lists_from_digit_keys(merged))
    except ValidationError as error:
        problems = "; ".join(
            f"{_describe_location(problem['loc'])}: {problem['msg']}" for problem in error.errors()
        )
        raise ConfigurationError(f"Configuration is not valid. {problems}") from error


def load_settings_from_process(settings_file: Path | None) -> Settings:
    """:func:`load_settings` with the process environment and the default file location."""
    path = settings_file if settings_file is not None else Path.cwd() / SETTINGS_FILE_NAME
    return load_settings(path, os.environ)


def _read_file(settings_file: Path) -> dict[str, Any]:
    if not settings_file.is_file():
        raise ConfigurationError(f"Settings file not found: {settings_file}")
    try:
        content = json.loads(settings_file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise ConfigurationError(
            f"Settings file is not valid JSON: {settings_file}: {error}"
        ) from error
    if not isinstance(content, dict):
        raise ConfigurationError(f"Settings file must hold a JSON object: {settings_file}")
    return {
        key.lower(): _normalise(item)
        for key, item in content.items()
        if not key.lower().startswith("_comment")
    }


def _normalise(value: Any) -> Any:
    """Lower-case every key, drop ``_comment`` keys, and turn lists into digit-keyed dicts.

    Lists become ``{"0": ..., "1": ...}`` so that ``Section__List__0`` can replace one item, as in
    .NET. :func:`_lists_from_digit_keys` turns them back before validation.
    """
    if isinstance(value, dict):
        return {
            key.lower(): _normalise(item)
            for key, item in value.items()
            if not key.lower().startswith("_comment")
        }
    if isinstance(value, list):
        if not value:
            return []  # an empty list stays a list; a dict here would fail validation
        return {str(index): _normalise(item) for index, item in enumerate(value)}
    return value


def _set_path(target: dict[str, Any], parts: list[str], value: str) -> None:
    node = target
    for part in parts[:-1]:
        child = node.get(part)
        # Not yet a dict: missing, a plain value, or an empty list from the file that the
        # environment now gives items to.
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def _lists_from_digit_keys(value: Any) -> Any:
    if isinstance(value, dict):
        converted = {key: _lists_from_digit_keys(item) for key, item in value.items()}
        if converted and all(key.isdigit() for key in converted):
            return [converted[key] for key in sorted(converted, key=int)]
        return converted
    return value


def _describe_location(location: tuple[int | str, ...]) -> str:
    return ":".join(str(part) for part in location) or "(root)"
