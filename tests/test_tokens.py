"""Token checks: the automated sign-in lines of the test card."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from pulseiq_agents.platform.auth.jwks import JwksCache
from pulseiq_agents.platform.auth.tokens import (
    Principal,
    TokenValidator,
    require_remaining_lifetime,
)
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.errors import ForbiddenError, NotSignedInError, SignInTooOldError
from tests.support import KID, FakeCommonUx, SettableClock, make_token, new_rsa_key, public_jwk


def _validator(settings: Settings, common_ux: FakeCommonUx, clock: SettableClock) -> TokenValidator:
    jwks = JwksCache(settings.common_ux_service.base_url, common_ux.client(), clock)
    return TokenValidator(settings.jwt, jwks)


@pytest.fixture
def common_ux() -> FakeCommonUx:
    return FakeCommonUx()


@pytest.fixture
def clock() -> SettableClock:
    return SettableClock()


@pytest.fixture
def validator(settings: Settings, common_ux: FakeCommonUx, clock: SettableClock) -> TokenValidator:
    return _validator(settings, common_ux, clock)


def validate(validator: TokenValidator, token: str) -> Principal:
    return asyncio.run(validator.validate(token))


def test_valid_token_gives_user_and_tenant(validator: TokenValidator) -> None:
    principal = validate(validator, make_token(sub="RJHA", tenant_id="STUK"))

    assert principal.user_id == "RJHA"
    assert principal.tenant_id == "STUK"


def test_bad_signature_is_refused(validator: TokenValidator) -> None:
    forged = make_token(private_key=new_rsa_key())  # same kid, another key

    with pytest.raises(NotSignedInError, match="InvalidSignatureError"):
        validate(validator, forged)


def test_expired_token_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError, match="ExpiredSignatureError"):
        validate(validator, make_token(expires_in=timedelta(seconds=-301)))


def test_token_expired_within_the_clock_skew_is_accepted(validator: TokenValidator) -> None:
    principal = validate(validator, make_token(expires_in=timedelta(seconds=-60)))

    assert principal.user_id == "RJHA"


def test_token_from_another_issuer_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError, match="InvalidIssuerError"):
        validate(validator, make_token(issuer="https://someone.else"))


def test_token_for_another_audience_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError, match="InvalidAudienceError"):
        validate(validator, make_token(audience="another-api"))


def test_hs256_token_is_refused_before_any_key_lookup(
    validator: TokenValidator, common_ux: FakeCommonUx
) -> None:
    with pytest.raises(NotSignedInError, match="HS256"):
        validate(validator, make_token(algorithm="HS256"))

    assert common_ux.calls == 0


def test_hs256_token_signed_with_the_public_key_is_refused(validator: TokenValidator) -> None:
    """The algorithm-confusion attack RsaSigningKeyProvider.cs lines 76-84 describes."""
    from cryptography.hazmat.primitives import serialization

    from tests.support import SIGNING_KEY

    public_pem = (
        SIGNING_KEY.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    import base64
    import hashlib
    import hmac
    import json

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": KID}).encode())
    payload = b64(
        json.dumps(
            {
                "sub": "X",
                "tenant_id": "STUK",
                "iss": "https://auth.nova.internal",
                "aud": "nova-api",
                "exp": 9999999999,
            }
        ).encode()
    )
    signature = b64(
        hmac.new(public_pem.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    )

    with pytest.raises(NotSignedInError, match="HS256"):
        validate(validator, f"{header}.{payload}.{signature}")


def test_alg_none_token_is_refused(validator: TokenValidator) -> None:
    import base64
    import json

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "none", "kid": KID}).encode())
    payload = b64(json.dumps({"sub": "X", "tenant_id": "STUK", "exp": 9999999999}).encode())

    with pytest.raises(NotSignedInError, match="none"):
        validate(validator, f"{header}.{payload}.")


def test_token_without_kid_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError, match="no kid"):
        validate(validator, make_token(kid=None))


def test_garbage_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError):
        validate(validator, "not.a.token")


def test_token_without_tenant_claim_is_403(validator: TokenValidator) -> None:
    with pytest.raises(ForbiddenError):
        validate(validator, make_token(tenant_id=None))


def test_token_without_sub_is_refused(validator: TokenValidator) -> None:
    with pytest.raises(NotSignedInError, match="MissingRequiredClaimError"):
        validate(validator, make_token(sub=None))


# --- keys from CommonUX -------------------------------------------------------------------------


def test_unknown_kid_fetches_again_but_not_more_than_once_a_minute(
    validator: TokenValidator, common_ux: FakeCommonUx, clock: SettableClock
) -> None:
    validate(validator, make_token())
    assert common_ux.calls == 1

    unknown = make_token(private_key=new_rsa_key(), kid="nova-unknown")
    with pytest.raises(NotSignedInError, match="not a CommonUX signing key"):
        validate(validator, unknown)
    assert common_ux.calls == 1  # within a minute of the first fetch: no new fetch

    clock.advance(timedelta(seconds=61))
    with pytest.raises(NotSignedInError):
        validate(validator, unknown)
    assert common_ux.calls == 2
    with pytest.raises(NotSignedInError):
        validate(validator, unknown)
    assert common_ux.calls == 2


def test_a_rotated_in_key_is_found_after_the_refetch(
    validator: TokenValidator, common_ux: FakeCommonUx, clock: SettableClock
) -> None:
    validate(validator, make_token())
    new_key = new_rsa_key()
    common_ux.keys.append(public_jwk(new_key, "nova-2026-12"))
    clock.advance(timedelta(minutes=2))

    principal = validate(validator, make_token(private_key=new_key, kid="nova-2026-12"))

    assert principal.user_id == "RJHA"


def test_a_key_removed_at_commonux_stops_working_within_24_hours(
    validator: TokenValidator, common_ux: FakeCommonUx, clock: SettableClock
) -> None:
    validate(validator, make_token())
    common_ux.keys.clear()
    clock.advance(timedelta(hours=23))
    validate(validator, make_token())  # still cached

    clock.advance(timedelta(hours=1))
    with pytest.raises(NotSignedInError):
        validate(validator, make_token())
    assert common_ux.calls == 2


def test_commonux_down_keeps_the_cached_keys(
    validator: TokenValidator, common_ux: FakeCommonUx, clock: SettableClock
) -> None:
    validate(validator, make_token())
    common_ux.reachable = False
    clock.advance(timedelta(hours=25))  # stale, so it tries to fetch

    principal = validate(validator, make_token())

    assert principal.user_id == "RJHA"
    assert common_ux.calls == 2


def test_jwks_entries_that_are_not_rs256_signing_keys_are_ignored(
    settings: Settings, clock: SettableClock
) -> None:
    from tests.support import SIGNING_KEY

    good = public_jwk(SIGNING_KEY, KID)
    common_ux = FakeCommonUx(
        keys=[
            {**good, "kid": "enc-key", "use": "enc"},
            {**good, "kid": "rs512", "alg": "RS512"},
            {"kty": "oct", "kid": "hmac", "k": "c2VjcmV0"},
            {"kty": "RSA", "kid": "broken", "n": "!!", "e": "AQAB"},
            good,
        ]
    )
    validator = _validator(settings, common_ux, clock)

    assert validate(validator, make_token()).user_id == "RJHA"
    for kid in ("enc-key", "rs512", "hmac", "broken"):
        with pytest.raises(NotSignedInError, match="not a CommonUX signing key"):
            validate(validator, make_token(kid=kid))


# --- token-lifetime helper ----------------------------------------------------------------------


def test_lifetime_helper_refuses_a_token_about_to_expire(
    settings: Settings, clock: SettableClock
) -> None:
    principal = Principal("RJHA", "STUK", expires_at=clock.now + timedelta(minutes=9, seconds=59))

    with pytest.raises(SignInTooOldError):
        require_remaining_lifetime(principal, settings.jwt, clock)


def test_lifetime_helper_accepts_enough_time_left(settings: Settings, clock: SettableClock) -> None:
    principal = Principal("RJHA", "STUK", expires_at=clock.now + timedelta(minutes=10))

    require_remaining_lifetime(principal, settings.jwt, clock)


def test_lifetime_helper_type_is_the_distinct_urn() -> None:
    assert SignInTooOldError.status == 401
    assert SignInTooOldError.type_uri == "urn:nova:pulseiq-agents:sign-in-too-old"
