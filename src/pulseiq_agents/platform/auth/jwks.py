"""The signing keys of Nova.CommonUX.Api, fetched from its JWKS document and cached.

Rules (prompt item 4; expert reply Q8):

* Keys come only from ``{CommonUxService:BaseUrl}/.well-known/jwks.json``
  (``JwksEndpointExtensions.cs`` line 11). No public key is held in this service's settings.
* A key is picked by the token's ``kid``.
* The document is fetched again when a ``kid`` is unknown, or when the cached copy is older than 24
  hours, but never more than once a minute. 24 hours is CommonUX's own ``Cache-Control: max-age``
  (``JwksEndpointExtensions.cs`` line 36), and it means a key CommonUX removes stops working here
  within a day.
* If CommonUX cannot be reached, the old keys are kept and a warning is logged.
* Only RSA signing keys for RS256 are taken from the document.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

from pulseiq_agents.platform.clock import Clock

JWKS_PATH = "/.well-known/jwks.json"
ALGORITHM = "RS256"

_log = logging.getLogger(__name__)


class JwksCache:
    """Holds CommonUX's public keys by ``kid``."""

    def __init__(
        self,
        common_ux_base_url: str,
        http_client: httpx.AsyncClient,
        clock: Clock,
        *,
        max_age: timedelta = timedelta(hours=24),
        min_fetch_interval: timedelta = timedelta(minutes=1),
        fetch_timeout_seconds: float = 5.0,
    ) -> None:
        self._url = common_ux_base_url.rstrip("/") + JWKS_PATH
        self._http = http_client
        self._clock = clock
        self._max_age = max_age
        self._min_interval = min_fetch_interval
        self._timeout = fetch_timeout_seconds
        self._keys: dict[str, RSAPublicKey] = {}
        self._fetched_at: datetime | None = None
        self._last_attempt_at: datetime | None = None
        self._lock = asyncio.Lock()

    @property
    def url(self) -> str:
        return self._url

    async def key_for(self, kid: str) -> RSAPublicKey | None:
        """The public key for ``kid``, fetching the document again if the rules allow."""
        if kid not in self._keys or self._is_stale():
            await self._refresh_if_allowed()
        return self._keys.get(kid)

    async def refresh(self) -> None:
        """Fetch now, unless a fetch happened within the last minute. Used at start-up."""
        await self._refresh_if_allowed()

    def _is_stale(self) -> bool:
        return self._fetched_at is None or self._clock() - self._fetched_at >= self._max_age

    async def _refresh_if_allowed(self) -> None:
        async with self._lock:
            now = self._clock()
            if (
                self._last_attempt_at is not None
                and now - self._last_attempt_at < self._min_interval
            ):
                return
            self._last_attempt_at = now
            try:
                response = await self._http.get(self._url, timeout=self._timeout)
                response.raise_for_status()
                keys = _rsa_keys(response.json())
            except (httpx.HTTPError, ValueError) as error:
                _log.warning(
                    "Could not fetch signing keys from CommonUX; keeping %d cached key(s)",
                    len(self._keys),
                    extra={"jwks_url": self._url, "error_type": type(error).__name__},
                )
                return
            self._keys = keys
            self._fetched_at = now
            _log.info(
                "Signing keys fetched from CommonUX",
                extra={"jwks_url": self._url, "kids": ",".join(sorted(keys))},
            )


def _rsa_keys(document: Any) -> dict[str, RSAPublicKey]:
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("the JWKS document has no 'keys' list")  # noqa: TRY004 - caught as a bad document
    keys: dict[str, RSAPublicKey] = {}
    for entry in document["keys"]:
        if not isinstance(entry, dict):
            continue
        kid = entry.get("kid")
        if (
            not isinstance(kid, str)
            or not kid
            or entry.get("kty") != "RSA"
            or entry.get("alg", ALGORITHM) != ALGORITHM
            or entry.get("use", "sig") != "sig"
        ):
            continue
        try:
            key = jwt.PyJWK(entry, algorithm=ALGORITHM).key
        except jwt.PyJWTError:
            _log.warning("Skipping a JWKS entry that is not a valid RSA key", extra={"kid": kid})
            continue
        if isinstance(key, RSAPublicKey):
            keys[kid] = key
    return keys
