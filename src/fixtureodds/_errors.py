from __future__ import annotations

from typing import Any

import httpx

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AuthenticationError",
    "BadRequestError",
    "FixtureOddsError",
    "InternalServerError",
    "NotFoundError",
    "PaymentRequiredError",
    "PermissionDeniedError",
    "RateLimitError",
]


class FixtureOddsError(Exception):
    """Base class of every error this library raises."""


class APIConnectionError(FixtureOddsError):
    """The request did not reach the API, or no response came back."""


class APITimeoutError(APIConnectionError):
    """The request timed out."""


class APIError(FixtureOddsError):
    """The API answered with an error status.

    ``code`` is the API's error code (``fixture_not_found``, ``demo_limited``, ...); the full list
    is in the API reference. ``body`` is the parsed JSON body, or ``None`` when it was not JSON.
    """

    def __init__(self, message: str, *, response: httpx.Response, code: str, body: Any) -> None:
        super().__init__(message)
        self.message = message
        self.response = response
        self.status_code = response.status_code
        self.code = code
        self.body = body

    def __str__(self) -> str:
        return f"{self.status_code} {self.code}: {self.message}"


class BadRequestError(APIError):
    """400: invalid parameters (``invalid_request``) or cursor (``invalid_cursor``)."""


class AuthenticationError(APIError):
    """401: no key (``missing_api_key``), or an invalid or revoked key (``invalid_api_key``)."""


class PaymentRequiredError(APIError):
    """402: the account has no active plan (``no_active_plan``)."""


class PermissionDeniedError(APIError):
    """403: the plan does not cover this (``site_not_in_plan``, ``history_not_in_plan``, ...), or
    the demo key asked for a fixture outside its set (``demo_limited``)."""


class NotFoundError(APIError):
    """404: unknown site, fixture or selection."""


class RateLimitError(APIError):
    """429: a per-minute limit (``scope == "minute"``) or the daily quota (``scope == "day"``) was
    reached. ``retry_after`` is the number of seconds until it resets."""

    def __init__(self, message: str, *, response: httpx.Response, code: str, body: Any) -> None:
        super().__init__(message, response=response, code=code, body=body)
        error = body.get("error") if isinstance(body, dict) else None
        error = error if isinstance(error, dict) else {}
        scope = error.get("scope")
        self.scope: str | None = scope if isinstance(scope, str) else None
        self.retry_after: float | None = _seconds(error.get("retryAfter"))
        if self.retry_after is None:
            self.retry_after = _seconds(response.headers.get("retry-after"))


class InternalServerError(APIError):
    """5xx: the API or the network in front of it failed. Safe to retry."""


_BY_STATUS: dict[int, type[APIError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    402: PaymentRequiredError,
    403: PermissionDeniedError,
    404: NotFoundError,
    429: RateLimitError,
}


def _seconds(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def error_from_response(response: httpx.Response) -> APIError:
    """Build the error for a non-2xx response."""
    try:
        body: Any = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str):
        code = f"http_{response.status_code}"
    if not isinstance(message, str):
        # Not an API error body: a proxy or CDN page, for example Cloudflare's "error code: 1010".
        text = response.text.strip()
        message = (
            text[:200] if text and len(text) <= 200 and "<" not in text else response.reason_phrase
        )
    status = response.status_code
    cls = _BY_STATUS.get(status) or (InternalServerError if status >= 500 else APIError)
    return cls(message, response=response, code=code, body=body)
