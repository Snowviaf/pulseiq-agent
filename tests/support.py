"""Test support: a fake CommonUX that serves a JWKS, token minting, a settable clock, services."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from opentelemetry import trace

from pulseiq_agents.platform.auth.jwks import JwksCache
from pulseiq_agents.platform.auth.tokens import TokenValidator
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.crm import CrmClient
from pulseiq_agents.platform.db.register import RunRegister, SummaryRegister
from pulseiq_agents.platform.gateway.gateway import ModelGateway
from pulseiq_agents.platform.purge import RetentionPurger
from pulseiq_agents.platform.services import Services
from pulseiq_agents.platform.telemetry import Telemetry
from tests.conftest import TEST_AUDIENCE, TEST_ISSUER
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.models import ScriptedModel

KID = "nova-2026-09"  # the kid the card expects on STUK staging tokens


def new_rsa_key() -> RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SIGNING_KEY = new_rsa_key()


def public_jwk(private_key: RSAPrivateKey, kid: str) -> dict[str, Any]:
    jwk: dict[str, Any] = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    return {**jwk, "kid": kid, "alg": "RS256", "use": "sig"}


def make_token(
    *,
    private_key: RSAPrivateKey = SIGNING_KEY,
    kid: str | None = KID,
    sub: str | None = "RJHA",
    tenant_id: str | None = "STUK",
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    expires_in: timedelta = timedelta(minutes=60),
    algorithm: str = "RS256",
    hmac_secret: str = "a-shared-secret-this-service-must-never-accept",
) -> str:
    """A token shaped like TokenService.cs issues: sub, tenant_id, jti, iss, aud, exp."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "jti": "test-jti",
        "iss": issuer,
        "aud": audience,
        "exp": now + int(expires_in.total_seconds()),
    }
    if sub is not None:
        claims["sub"] = sub
    if tenant_id is not None:
        claims["tenant_id"] = tenant_id
    headers = {"kid": kid} if kid is not None else {}
    if algorithm == "RS256":
        return jwt.encode(claims, private_key, algorithm="RS256", headers=headers)
    return jwt.encode(claims, hmac_secret, algorithm=algorithm, headers=headers)


@dataclass
class FakeCommonUx:
    """Serves ``/.well-known/jwks.json`` and counts how often it is asked."""

    keys: list[dict[str, Any]] = field(default_factory=lambda: [public_jwk(SIGNING_KEY, KID)])
    reachable: bool = True
    calls: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if not self.reachable:
            raise httpx.ConnectError("CommonUX is down", request=request)
        assert request.url.path == "/.well-known/jwks.json"
        return httpx.Response(200, json={"keys": self.keys})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


@dataclass
class SettableClock:
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


def make_services(
    settings: Settings,
    common_ux: FakeCommonUx | None = None,
    clock: SettableClock | None = None,
    tracer: trace.Tracer | None = None,
    store: InMemoryRunStore | None = None,
    model: ScriptedModel | None = None,
    summary_store: InMemorySummaryStore | None = None,
    crm: CrmClient | None = None,
) -> Services:
    common_ux = common_ux or FakeCommonUx()
    clock = clock or SettableClock()
    tracer = tracer or trace.NoOpTracer()
    http_client = common_ux.client()
    jwks = JwksCache(settings.common_ux_service.base_url, http_client, clock)
    register = RunRegister(
        store if store is not None else InMemoryRunStore(), settings.database.db_type
    )
    summaries = SummaryRegister(
        summary_store if summary_store is not None else InMemorySummaryStore()
    )
    purger = RetentionPurger(register, settings.retention, clock, summaries)
    gateway = ModelGateway(
        settings.model,
        settings.tenant,
        (model or ScriptedModel()).model(),
        register,
        purger,
        tracer,
        clock,
    )
    return Services(
        settings=settings,
        telemetry=Telemetry(tracer, lambda: None),
        clock=clock,
        http_client=http_client,
        jwks=jwks,
        token_validator=TokenValidator(settings.jwt, jwks),
        run_register=register,
        summary_register=summaries,
        purger=purger,
        gateway=gateway,
        crm=crm,
    )
