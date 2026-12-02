"""What the sync and async clients share: options, request building, retries and pages."""

from __future__ import annotations

import os
import platform
import random
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Generic, Iterator, Mapping, Sequence, TypeVar
from urllib.parse import quote

import httpx

from ._errors import FixtureOddsError, RateLimitError
from ._version import __version__

DEFAULT_BASE_URL = "https://fixtureodds.com"
DEFAULT_SITE = "1xbet"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 2
MAX_RETRY_WAIT = 60.0
"""Longest wait, in seconds, before retrying a rate-limited request. A longer wait (the daily quota)
raises RateLimitError instead."""

USER_AGENT = f"fixtureodds-python/{__version__} (python {platform.python_version()})"

T = TypeVar("T")

ParamValue = str | int | float | bool | date | datetime | Sequence[str] | None
TimeValue = str | date | datetime | None


def resolve_api_key(api_key: str | None) -> str:
    key = api_key or os.environ.get("FIXTUREODDS_API_KEY") or os.environ.get("FIXTUREODDS_KEY")
    if not key:
        raise FixtureOddsError(
            "No API key. Pass api_key=... or set FIXTUREODDS_API_KEY. "
            'To try the API without an account, use api_key="demo".'
        )
    return key


def resolve_base_url(base_url: str | None) -> str:
    return (base_url or os.environ.get("FIXTUREODDS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def segment(value: str | int) -> str:
    """A URL path segment, escaped."""
    text = str(value)
    if not text:
        raise ValueError("path parameters cannot be empty")
    return quote(text, safe="")


def format_param(value: ParamValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value)
    return str(value)


def build_params(**params: ParamValue) -> dict[str, str]:
    return {name: format_param(value) for name, value in params.items() if value is not None}


@dataclass(frozen=True)
class Request:
    path: str
    params: Mapping[str, str]
    auth: bool = True


def headers_for(api_key: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if api_key is not None:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


@dataclass(frozen=True)
class RateLimit:
    """The daily quota, from the headers of the last authenticated response."""

    limit: int
    """Requests allowed per UTC day."""
    remaining: int
    """Requests left today."""
    reset: datetime
    """When the quota resets (next 00:00 UTC)."""
    demo: bool = False
    """The response came from the demo key."""


def rate_limit_from(response: httpx.Response) -> RateLimit | None:
    headers = response.headers
    try:
        limit = int(headers["x-ratelimit-limit"])
        remaining = int(headers["x-ratelimit-remaining"])
        reset = datetime.fromtimestamp(int(headers["x-ratelimit-reset"]), tz=timezone.utc)
    except (KeyError, ValueError, OverflowError, OSError):
        return None
    return RateLimit(limit, remaining, reset, headers.get("x-fixtureodds-demo") == "true")


RETRY_STATUSES = frozenset({500, 502, 503, 504})


def backoff(attempt: int) -> float:
    """Seconds to wait before retry number ``attempt`` (0-based) after a server or network error."""
    return min(0.5 * 2.0**attempt, 8.0) * random.uniform(0.75, 1.0)


def retry_wait(error: Exception, attempt: int) -> float | None:
    """Seconds to wait before retrying after ``error``, or ``None`` to raise it."""
    if isinstance(error, RateLimitError):
        if error.scope == "day":
            return None
        wait = error.retry_after if error.retry_after is not None else backoff(attempt)
        return wait if wait <= MAX_RETRY_WAIT else None
    status = getattr(error, "status_code", None)
    if status is None or status in RETRY_STATUSES:
        return backoff(attempt)
    return None


class Page(Generic[T]):
    """One page of a list. Iterate over it for its items; ``next_cursor`` fetches the next page.

    The client's ``iter_*`` methods follow the cursor for you.
    """

    def __init__(self, data: list[T], meta: dict[str, Any]) -> None:
        self.data = data
        self.meta = meta

    @property
    def next_cursor(self) -> str | None:
        cursor = self.meta.get("nextCursor")
        return cursor if isinstance(cursor, str) and cursor else None

    @property
    def has_more(self) -> bool:
        return self.next_cursor is not None

    def __iter__(self) -> Iterator[T]:
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)

    def __getitem__(self, index: int) -> T:
        return self.data[index]

    def __repr__(self) -> str:
        return f"Page(items={len(self.data)}, next_cursor={self.next_cursor!r})"


# Request builders, one per operation (operationId in the OpenAPI spec).


def list_sites() -> Request:
    return Request("/api/v1/sites", {})


def list_leagues(site: str) -> Request:
    return Request(f"/api/v1/{segment(site)}/leagues", {})


def list_fixtures(
    site: str,
    *,
    league: str | None,
    from_: TimeValue,
    to: TimeValue,
    status: str | Sequence[str] | None,
    family: str | None,
    limit: int | None,
    cursor: str | None,
) -> Request:
    params = build_params(
        league=league, to=to, status=status, family=family, limit=limit, cursor=cursor
    )
    if from_ is not None:
        params["from"] = format_param(from_)
    return Request(f"/api/v1/{segment(site)}/fixtures", params)


def get_fixture(site: str, fixture: str) -> Request:
    return Request(f"/api/v1/{segment(site)}/fixtures/{segment(fixture)}", {})


def prices(
    site: str,
    fixture: str,
    view: str,
    *,
    family: str | None,
    period: int | None,
    include_closed: bool | None,
    format: str | None,
) -> Request:
    params = build_params(family=family, period=period, includeClosed=include_closed, format=format)
    return Request(f"/api/v1/{segment(site)}/fixtures/{segment(fixture)}/{view}", params)


def get_fixture_history(
    site: str,
    fixture: str,
    *,
    family: str | None,
    since: TimeValue,
    limit: int | None,
    cursor: str | None,
    format: str | None,
) -> Request:
    params = build_params(family=family, since=since, limit=limit, cursor=cursor, format=format)
    return Request(f"/api/v1/{segment(site)}/fixtures/{segment(fixture)}/history", params)


def get_selection_history(
    site: str,
    selection: int | str,
    *,
    from_: TimeValue,
    to: TimeValue,
    limit: int | None,
    cursor: str | None,
    format: str | None,
) -> Request:
    params = build_params(to=to, limit=limit, cursor=cursor, format=format)
    if from_ is not None:
        params["from"] = format_param(from_)
    return Request(f"/api/v1/{segment(site)}/selections/{segment(selection)}/history", params)


def list_plans() -> Request:
    return Request("/api/plans", {}, auth=False)


def get_coverage() -> Request:
    return Request("/api/coverage", {}, auth=False)
