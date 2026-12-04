"""The seven RequestContext fields the browser app adds to every POST and PATCH body.

Shape and rules from ``openapi/_shared/nova-common.yaml`` (``RequestContext``, lines 72-123): all
seven are required, and ``ip_address`` may be null. Request bodies are closed: a field that is not
declared is a 400 naming it.

Identity never comes from here. ``tenant_id`` and ``user_id`` are only compared with the token
(403 if they differ). ``company_code`` and ``branch_code`` are taken from the body (expert reply
Q13). ``ip_address`` goes to ``updated_at`` and is never used for a security decision.

No request model may declare a field with one of these seven names itself: a company filter is
``filter_company_code``, as the Spectral rule ``nova-no-inline-context-fields`` requires.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

CONTEXT_FIELD_NAMES = (
    "tenant_id",
    "company_code",
    "branch_code",
    "user_id",
    "browser_locale",
    "browser_timezone",
    "ip_address",
)


class RequestContext(BaseModel):
    """Base of every request body."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(max_length=10, description="Must match the token's tenant_id claim.")
    company_code: str = Field(max_length=10, description="Company code, not a company id.")
    branch_code: str = Field(max_length=10, description="Branch code, not a branch id.")
    user_id: str = Field(description="Must match the token's user (sub claim).")
    browser_locale: str = Field(pattern=r"^[a-z]{2}(-[A-Za-z0-9]{2,8})*$")
    browser_timezone: str = Field(description="IANA time zone name.")
    ip_address: str | None = Field(description="Caller IP; null when unknown. Required.")
