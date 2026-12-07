"""Route dependencies for ``/api/v1``: sign-in, then the request-context identity check.

Order, as ``architecture-decisions.md`` sections 12 and 18 set it:

1. No token, or a token that fails a check: 401.
2. A missing or malformed RequestContext field: 400 (left to body validation).
3. The token's ``tenant_id`` is not this installation's tenant (``ServiceIdentity:TenantId``),
   or ``tenant_id`` or ``user_id`` in the body differs from the token: 403. One installation serves
   exactly one tenant (expert ruling X50), so the daily cost total needs no tenant filter. Tenants
   are compared exactly, the user ignoring case (expert reply Q5; ``RequestContextValidator.cs``
   line 80 and ``LeadsAuthoriser.cs`` line 89).
4. Any other body problem, such as an unknown field: 400.

Query parameters are not used on ``/api/v1`` (wire rules), so a request that sends one is a 400.
"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from pulseiq_agents.api.request_context import CONTEXT_FIELD_NAMES
from pulseiq_agents.platform.auth.tokens import Principal
from pulseiq_agents.platform.errors import ForbiddenError, NotSignedInError
from pulseiq_agents.platform.services import Services

_bearer = HTTPBearer(auto_error=False, scheme_name="bearerAuth")


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


async def signed_in(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """The caller from a valid bearer token, or 401."""
    if credentials is None or not credentials.credentials:
        raise NotSignedInError("no bearer token", token_sent=False)
    return await services_of(request).token_validator.validate(credentials.credentials)


async def caller(
    request: Request, principal: Annotated[Principal, Depends(signed_in)]
) -> Principal:
    """The signed-in caller, after its tenant is checked against the installation's, and the
    body's tenant and user against the token."""
    if request.url.query:
        raise RequestValidationError(
            [
                {
                    "type": "query_not_allowed",
                    "loc": ("query",),
                    "msg": "Query parameters are not used; send every field in the JSON body.",
                }
            ]
        )
    try:
        body = json.loads(await request.body())
    except json.JSONDecodeError, UnicodeDecodeError:
        return principal  # body validation answers 400
    if not isinstance(body, dict) or any(name not in body for name in CONTEXT_FIELD_NAMES):
        return principal  # a missing context field is a 400, which comes before the 403
    tenant_id, user_id = body["tenant_id"], body["user_id"]
    if not isinstance(tenant_id, str) or not isinstance(user_id, str):
        return principal  # a wrongly typed field is a 400
    if principal.tenant_id != services_of(request).settings.service_identity.tenant_id:
        raise ForbiddenError("token tenant_id is not this installation's tenant")
    if tenant_id != principal.tenant_id:
        raise ForbiddenError("request tenant_id differs from the token")
    if user_id.casefold() != principal.user_id.casefold():
        raise ForbiddenError("request user_id differs from the token")
    return principal


Caller = Annotated[Principal, Depends(caller)]
"""Use as a route parameter type: ``principal: Caller``."""
