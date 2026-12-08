"""The service's one small exception hierarchy.

Two families:

* :class:`StartupError` and its children stop the service (or a command) before it serves anything.
* :class:`ProblemError` and its children are answered to a caller as RFC 9457 Problem Details. Each
  carries a fixed status, ``type``, ``title`` and ``detail``. They never carry a provider's or a
  library's own message: that goes to the log under the correlation id instead.

The mapping to an HTTP response is done once, in ``pulseiq_agents.api.problems``.
"""

from __future__ import annotations

from typing import ClassVar, Literal

FailureClass = Literal["llm_provider", "credential", "limit", "logic"]
"""How a failed model call is classified, in the run register and in logs."""

_TYPE_PREFIX = "urn:nova:pulseiq-agents:"


class PulseIqError(Exception):
    """Base of every exception this service raises on purpose."""


# --- Start-up -----------------------------------------------------------------------------------


class StartupError(PulseIqError):
    """The service or a command cannot start. The message says what to fix."""


class ConfigurationError(StartupError):
    """The settings file or environment is missing a value or holds a wrong one."""


class SecretDecryptionError(StartupError):
    """An encrypted setting could not be decrypted with ``ENCRYPTION_KEY``."""


class DatabaseStartupError(StartupError):
    """The database could not be reached, or an expected migration script is missing."""


# --- Answered to a caller as Problem Details ----------------------------------------------------


class ProblemError(PulseIqError):
    """An error answered as Problem Details. Subclasses fix every field."""

    status: ClassVar[int] = 500
    type_uri: ClassVar[str] = "about:blank"
    title: ClassVar[str] = "Internal Server Error"
    detail: ClassVar[str] = "An unexpected error occurred."

    def __init__(
        self,
        log_message: str = "",
        *,
        headers: dict[str, str] | None = None,
        errors: dict[str, list[str]] | None = None,
    ) -> None:
        """``log_message`` is for the log only; it is never sent to the caller. ``headers`` are
        added to the response (for example ``Retry-After``). ``errors`` are field-level messages
        (a 400), written by this service, never echoing a value sent."""
        super().__init__(log_message or self.title)
        self.log_message = log_message or self.title
        self.headers = dict(headers or {})
        self.errors = errors


# WWW-Authenticate on every 401 (expert ruling X46). No token: the bare challenge. A token sent and
# refused: error="invalid_token", as ASP.NET's JwtBearerHandler sends it. Never error_description:
# ASP.NET's quotes the token's claim values; this service is stricter on purpose.
CHALLENGE_NO_TOKEN = "Bearer"  # noqa: S105 - an HTTP challenge, not a secret
CHALLENGE_TOKEN_REFUSED = 'Bearer error="invalid_token"'  # noqa: S105 - not a secret
WWW_AUTHENTICATE = "WWW-Authenticate"


class NotSignedInError(ProblemError):
    """No token, or a token that fails any check. Never says which check failed.

    ``token_sent`` is False only when the request carried no bearer token at all.
    """

    status = 401
    title = "Unauthorized"
    detail = "Sign-in required."

    def __init__(self, log_message: str = "", *, token_sent: bool = True) -> None:
        challenge = CHALLENGE_TOKEN_REFUSED if token_sent else CHALLENGE_NO_TOKEN
        super().__init__(log_message, headers={WWW_AUTHENTICATE: challenge})


class SignInTooOldError(ProblemError):
    """The token expires too soon to start long work (the token-lifetime helper).

    A token was sent and is refused, so the challenge says ``invalid_token``.
    """

    status = 401
    type_uri = _TYPE_PREFIX + "sign-in-too-old"
    title = "Sign-in expires too soon"
    detail = "Your sign-in expires too soon to start this work. Sign in again, then retry."

    def __init__(self, log_message: str = "") -> None:
        super().__init__(log_message, headers={WWW_AUTHENTICATE: CHALLENGE_TOKEN_REFUSED})


class ForbiddenError(ProblemError):
    """Signed in, but the request's tenant or user is not the token's."""

    status = 403
    title = "Forbidden"
    detail = "You don't have access to this."


class ModelCallError(ProblemError):
    """A model call through the gateway failed. ``failure_class`` is written to the run register."""

    failure_class: ClassVar[FailureClass] = "logic"


class DailyLimitReachedError(ModelCallError):
    """The installation's daily cost limit is reached. No model call was made."""

    failure_class = "limit"
    status = 429
    type_uri = _TYPE_PREFIX + "daily-limit-reached"
    title = "Daily AI limit reached"
    detail = (
        "The daily AI cost limit for this installation has been reached, so no AI call was made. "
        "Try again tomorrow, or ask your administrator to raise the limit."
    )


class ModelKeyRejectedError(ModelCallError):
    """The provider rejected the installation's model key."""

    failure_class = "credential"
    status = 503
    type_uri = _TYPE_PREFIX + "model-key-rejected"
    title = "AI model key rejected"
    detail = (
        "The AI provider rejected this installation's model key. "
        "Ask your administrator to check the model key."
    )


class ModelUnavailableError(ModelCallError):
    """The provider could not be reached, failed, or did not answer in time."""

    failure_class = "llm_provider"
    status = 502
    type_uri = _TYPE_PREFIX + "model-unavailable"
    title = "AI model unavailable"
    detail = (
        "The AI model could not be reached or did not answer in time. Please try again shortly."
    )


class ModelReplyUnusableError(ModelCallError):
    """The model refused, was cut off, or sent a reply that cannot be used."""

    failure_class = "logic"
    status = 502
    type_uri = _TYPE_PREFIX + "model-reply-unusable"
    title = "AI model reply unusable"
    detail = (
        "The AI model's reply could not be used. Please try again; "
        "if it keeps happening, tell your administrator."
    )


# --- Call summary (M1-S1) -----------------------------------------------------------------------


class FieldsInvalidError(ProblemError):
    """A 400 found after body validation (a date range, a filter value, a blank branch)."""

    status = 400
    title = "Validation failed"
    detail = "One or more fields are invalid."

    def __init__(self, errors: dict[str, list[str]], log_message: str = "") -> None:
        super().__init__(log_message or "invalid: " + ",".join(sorted(errors)), errors=errors)


class NotFoundError(ProblemError):
    """404, one wording for every case: not the caller's call, no such call, summaries off."""

    status = 404
    title = "Not found"
    detail = "Not found."


class SummaryNotStartableError(ProblemError):
    """409: already being summarised, already summarised, or the text is no longer available."""

    status = 409
    type_uri = _TYPE_PREFIX + "summary-not-startable"
    title = "This call cannot be summarised now"
    detail = "This call cannot be summarised now. Open it again to see where it stands."


class CallsUnavailableError(ProblemError):
    """502: Nova.CRM.Api could not be reached, timed out or failed (expert ruling X67)."""

    status = 502
    type_uri = _TYPE_PREFIX + "crm-unavailable"
    title = "Calls cannot be loaded just now"
    detail = "The call records could not be reached. Try again shortly."


class TooManyRequestsError(ProblemError):
    """429 passed on from Nova.CRM.Api, with its ``Retry-After`` (X67)."""

    status = 429
    title = "Too Many Requests"
    detail = "Too many requests. Please try again shortly."

    def __init__(self, retry_after_seconds: int, log_message: str = "") -> None:
        super().__init__(log_message, headers={"Retry-After": str(retry_after_seconds)})
