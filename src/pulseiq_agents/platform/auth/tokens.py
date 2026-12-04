"""Checks a NovaDhruv sign-in token and takes the user and tenant from it.

What is checked (prompt item 4):

* Algorithm: RS256 only. The allowed list is fixed here, never read from the token or from
  configuration. A token with any other ``alg`` (HS256, none) is refused before a key is looked up.
* Signature: against the CommonUX key named by the token's ``kid``. A token without ``kid`` is
  refused (in .NET such a token would fall back to the legacy HS256 secret, which this service
  never holds).
* Issuer, audience and expiry, with ``Jwt:ClockSkewSeconds`` of tolerance (default 300, the
  Microsoft default ``TokenValidationParameters.DefaultClockSkew``, so a token another Nova service
  accepts is accepted here).
* Claims: the user is ``sub`` and the tenant is ``tenant_id``, as ``TokenService.cs`` lines 41-42
  write them. A token without ``tenant_id`` is a 403, as the wire contract says
  (``lovable-api-verification.md`` section 5); any other failure is a 401 that does not say which
  check failed.

This service never refreshes or stores a token.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from pulseiq_agents.platform.auth.jwks import ALGORITHM, JwksCache
from pulseiq_agents.platform.clock import Clock
from pulseiq_agents.platform.config import JwtSettings
from pulseiq_agents.platform.errors import ForbiddenError, NotSignedInError, SignInTooOldError

USER_CLAIM = "sub"
TENANT_CLAIM = "tenant_id"
_ALLOWED_ALGORITHMS = (ALGORITHM,)


@dataclass(frozen=True)
class Principal:
    """The signed-in caller, as the token says."""

    user_id: str
    tenant_id: str
    expires_at: datetime


class TokenValidator:
    """Validates bearer tokens against CommonUX's keys."""

    def __init__(self, settings: JwtSettings, jwks: JwksCache) -> None:
        self._settings = settings
        self._jwks = jwks

    async def validate(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise NotSignedInError("token is not a readable JWT") from error
        if header.get("alg") not in _ALLOWED_ALGORITHMS:
            raise NotSignedInError(f"token algorithm '{header.get('alg')}' is not allowed")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise NotSignedInError("token has no kid")
        key = await self._jwks.key_for(kid)
        if key is None:
            raise NotSignedInError(f"token kid '{kid}' is not a CommonUX signing key")
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=list(_ALLOWED_ALGORITHMS),
                audience=self._settings.audience,
                issuer=self._settings.issuer,
                leeway=self._settings.clock_skew_seconds,
                options={"require": ["exp", "iss", "aud", USER_CLAIM]},
            )
        except jwt.PyJWTError as error:
            raise NotSignedInError(f"token refused: {type(error).__name__}") from error
        user_id = claims.get(USER_CLAIM)
        if not isinstance(user_id, str) or not user_id:
            raise NotSignedInError("token has no usable sub claim")
        tenant_id = claims.get(TENANT_CLAIM)
        if not isinstance(tenant_id, str) or not tenant_id:
            raise ForbiddenError("token has no tenant_id claim")
        return Principal(
            user_id=user_id,
            tenant_id=tenant_id,
            expires_at=datetime.fromtimestamp(int(claims["exp"]), tz=UTC),
        )


def require_remaining_lifetime(principal: Principal, settings: JwtSettings, clock: Clock) -> None:
    """Refuse to start long work when the token expires within ``Jwt:MinRemainingLifetimeMinutes``.

    For later sprints, before work that outlives a short request. No clock tolerance is applied.
    Raises :class:`SignInTooOldError` (401, ``urn:nova:pulseiq-agents:sign-in-too-old``).
    """
    remaining = principal.expires_at - clock()
    minimum = timedelta(minutes=settings.min_remaining_lifetime_minutes)
    if remaining < minimum:
        raise SignInTooOldError(
            f"token expires in {int(remaining.total_seconds())}s; "
            f"at least {int(minimum.total_seconds())}s is required"
        )
