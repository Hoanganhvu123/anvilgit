"""Structured exception hierarchy for the AnvilGit SDK."""

from __future__ import annotations

from typing import Any


class AnvilGitError(Exception):
    """Base error raised by the AnvilGit SDK."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str = "ANVILGIT_ERROR",
        details: Any = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details
        self.request_id = request_id


class AnvilGitBadRequestError(AnvilGitError):
    """HTTP 400 validation or policy violation."""


class AnvilGitSSRFError(AnvilGitBadRequestError):
    """HTTP 400 SSRF URL blocked by outbound security guard."""


class AnvilGitAuthError(AnvilGitError):
    """HTTP 401 missing, malformed, expired, or revoked credentials."""


class AnvilGitForbiddenError(AnvilGitError):
    """HTTP 403 insufficient role, scope, or immutable audit write block."""


class AnvilGitNotFoundError(AnvilGitError):
    """HTTP 404 requested forge entity does not exist."""


class AnvilGitConflictError(AnvilGitError):
    """HTTP 409 optimistic lock, duplicate slug, or queue conflict."""


class AnvilGitValidationError(AnvilGitError):
    """HTTP 422 semantic validation error or tamper gate rejection."""


class AnvilGitTamperBlockedError(AnvilGitValidationError):
    """Raised when an Agent Trail is blocked by assertion tampering."""


class AnvilGitRateLimitError(AnvilGitError):
    """HTTP 429 rate limit exceeded."""


class AnvilGitServerError(AnvilGitError):
    """HTTP 5xx upstream server error."""


class AnvilGitBisectError(AnvilGitError):
    """Raised when binary bisection cannot isolate a culprit."""


def error_from_response(
    status_code: int,
    body: Any,
    *,
    request_id: str | None = None,
) -> AnvilGitError:
    """Map an HTTP status code and JSON body to a typed SDK exception."""
    message = f"HTTP {status_code}"
    if isinstance(body, dict):
        detail = body.get("detail") or body.get("message") or body.get("error")
        if detail:
            message = str(detail)
    elif isinstance(body, str) and body.strip():
        message = body.strip()[:400]

    mapping: dict[int, type[AnvilGitError]] = {
        400: AnvilGitBadRequestError,
        401: AnvilGitAuthError,
        403: AnvilGitForbiddenError,
        404: AnvilGitNotFoundError,
        409: AnvilGitConflictError,
        422: AnvilGitValidationError,
        429: AnvilGitRateLimitError,
    }
    exc_cls = mapping.get(status_code)
    if exc_cls is None:
        exc_cls = AnvilGitServerError if status_code >= 500 else AnvilGitError
    if status_code == 400 and "ssrf" in message.lower():
        exc_cls = AnvilGitSSRFError
    return exc_cls(message, status_code=status_code, details=body, request_id=request_id)
