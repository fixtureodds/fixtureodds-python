from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import httpx
import pytest

import fixtureodds
from fixtureodds import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    FixtureOdds,
    FixtureOddsError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    _client,
)

FIXTURE = {
    "id": "ev_q7mxk2r4bt9a",
    "league": {"id": "lg_k3j9p2m7q4xa", "name": "England. Premier League"},
    "home": "Riverside United",
    "away": "Kingsport City",
    "startsAt": "2026-12-05T15:00:00Z",
    "status": "scheduled",
    "families": ["fouls", "corners"],
    "pricedAt": "2026-12-05T14:52:07Z",
}
QUOTA = {
    "x-ratelimit-limit": "300",
    "x-ratelimit-remaining": "299",
    "x-ratelimit-reset": "1796256000",
}

Handler = Callable[[httpx.Request], httpx.Response]


def ok(data: Any, meta: dict[str, Any] | None = None, **headers: str) -> httpx.Response:
    return httpx.Response(
        200, json={"data": data, "meta": meta or {}}, headers={**QUOTA, **headers}
    )


def fail(status: int, code: str, message: str = "nope", **extra: Any) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, **extra}})


def make(handler: Handler, **options: Any) -> tuple[FixtureOdds, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(record))
    return FixtureOdds(options.pop("api_key", "fo_live_test"), http_client=http, **options), seen


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr(_client.time, "sleep", waits.append)
    return waits


# Keys and options


def test_api_key_from_argument_env_or_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIXTUREODDS_API_KEY", raising=False)
    monkeypatch.delenv("FIXTUREODDS_KEY", raising=False)
    with pytest.raises(FixtureOddsError, match='api_key="demo"'):
        FixtureOdds()
    monkeypatch.setenv("FIXTUREODDS_KEY", "fo_live_old")
    assert FixtureOdds().api_key == "fo_live_old"
    monkeypatch.setenv("FIXTUREODDS_API_KEY", "fo_live_env")
    assert FixtureOdds().api_key == "fo_live_env"
    assert FixtureOdds("demo").api_key == "demo"


def test_base_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIXTUREODDS_BASE_URL", "http://localhost:8080/")
    assert FixtureOdds("demo").base_url == "http://localhost:8080"
    assert FixtureOdds("demo", base_url="https://example.test").base_url == "https://example.test"


def test_sends_key_user_agent_and_default_site() -> None:
    client, seen = make(lambda r: ok([FIXTURE], {"site": "1xbet", "count": 1, "nextCursor": None}))
    page = client.list_fixtures()
    request = seen[0]
    assert request.url.path == "/api/v1/1xbet/fixtures"
    assert request.url.host == "fixtureodds.com"
    assert request.headers["authorization"] == "Bearer fo_live_test"
    assert request.headers["user-agent"].startswith(f"fixtureodds-python/{fixtureodds.__version__}")
    assert request.headers["accept"] == "application/json"
    assert page.data == [FIXTURE]
    assert page[0]["home"] == "Riverside United"
    assert len(page) == 1
    assert not page.has_more


def test_query_parameters_are_formatted() -> None:
    client, seen = make(lambda r: ok([], {"nextCursor": None}))
    client.list_fixtures(
        site="otherbook",
        league="lg_k3j9p2m7q4xa",
        from_=datetime(2026, 12, 5, 12, 0),
        to=date(2026, 12, 7),
        status=["scheduled", "live"],
        family="corners",
        limit=200,
    )
    request = seen[0]
    assert request.url.path == "/api/v1/otherbook/fixtures"
    assert dict(request.url.params) == {
        "league": "lg_k3j9p2m7q4xa",
        "from": "2026-12-05T12:00:00+00:00",
        "to": "2026-12-07",
        "status": "scheduled,live",
        "family": "corners",
        "limit": "200",
    }


def test_aware_datetimes_keep_their_offset() -> None:
    client, seen = make(lambda r: ok([], {"nextCursor": None}))
    tz = timezone(timedelta(hours=3))
    client.get_fixture_history("ev_q7mxk2r4bt9a", since=datetime(2026, 12, 1, 9, 30, tzinfo=tz))
    assert seen[0].url.params["since"] == "2026-12-01T09:30:00+03:00"


def test_prices_endpoints() -> None:
    client, seen = make(lambda r: ok([]))
    client.get_markets(
        "ev_q7mxk2r4bt9a", family="fouls", period=0, include_closed=True, format="american"
    )
    client.get_stats("ev_q7mxk2r4bt9a", include_closed=False)
    assert seen[0].url.path == "/api/v1/1xbet/fixtures/ev_q7mxk2r4bt9a/markets"
    assert dict(seen[0].url.params) == {
        "family": "fouls",
        "period": "0",
        "includeClosed": "true",
        "format": "american",
    }
    assert seen[1].url.path == "/api/v1/1xbet/fixtures/ev_q7mxk2r4bt9a/stats"
    assert dict(seen[1].url.params) == {"includeClosed": "false"}


def test_path_segments_are_escaped() -> None:
    client, seen = make(lambda r: ok(FIXTURE))
    client.get_fixture("ev_a/../b?x")
    assert seen[0].url.raw_path == b"/api/v1/1xbet/fixtures/ev_a%2F..%2Fb%3Fx"


def test_selection_history_window() -> None:
    client, seen = make(lambda r: ok([], {"nextCursor": None}))
    client.get_selection_history(48213907, from_="2026-12-01", to="2026-12-05T15:00:00Z", limit=10)
    assert seen[0].url.path == "/api/v1/1xbet/selections/48213907/history"
    assert dict(seen[0].url.params) == {
        "from": "2026-12-01",
        "to": "2026-12-05T15:00:00Z",
        "limit": "10",
    }


def test_public_endpoints_send_no_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/plans":
            return httpx.Response(200, json={"plans": [{"code": "pro"}]})
        return httpx.Response(200, json={"generatedAt": "2026-12-02T12:00:00Z", "sites": []})

    client, seen = make(handler)
    assert client.list_plans() == [{"code": "pro"}]
    assert client.get_coverage()["sites"] == []
    assert all("authorization" not in r.headers for r in seen)
    assert client.rate_limit is None


def test_rate_limit_headers_are_kept() -> None:
    client, _ = make(lambda r: ok([], **{"x-fixtureodds-demo": "true"}))
    client.list_sites()
    assert client.rate_limit is not None
    assert client.rate_limit.limit == 300
    assert client.rate_limit.remaining == 299
    assert client.rate_limit.reset == datetime(2026, 12, 3, tzinfo=timezone.utc)
    assert client.rate_limit.demo is True


# Pagination


def test_iter_fixtures_follows_the_cursor() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("cursor") == "c2":
            return ok([{**FIXTURE, "id": "ev_bbbbbbbbbbbb"}], {"nextCursor": None})
        return ok([FIXTURE], {"nextCursor": "c2"})

    client, seen = make(handler)
    ids = [f["id"] for f in client.iter_fixtures(family="fouls", limit=1)]
    assert ids == ["ev_q7mxk2r4bt9a", "ev_bbbbbbbbbbbb"]
    assert [r.url.params.get("cursor") for r in seen] == [None, "c2"]
    assert all(r.url.params["family"] == "fouls" and r.url.params["limit"] == "1" for r in seen)


def test_iterators_are_lazy() -> None:
    client, seen = make(lambda r: ok([], {"nextCursor": None}))
    iterator = client.iter_fixture_history("ev_q7mxk2r4bt9a")
    assert seen == []
    assert list(iterator) == []
    assert len(seen) == 1


def test_iter_selection_history() -> None:
    points = [{"ts": "2026-12-01T09:10:00Z", "price": 1.95, "blocked": False}]

    def handler(request: httpx.Request) -> httpx.Response:
        if "cursor" in request.url.params:
            return ok(points, {"nextCursor": None})
        return ok(points, {"nextCursor": "next"})

    client, _ = make(handler)
    assert list(client.iter_selection_history(48213907)) == points * 2


# Errors


@pytest.mark.parametrize(
    ("status", "code", "error_type"),
    [
        (400, "invalid_request", BadRequestError),
        (401, "invalid_api_key", AuthenticationError),
        (402, "no_active_plan", fixtureodds.PaymentRequiredError),
        (403, "demo_limited", PermissionDeniedError),
        (404, "fixture_not_found", NotFoundError),
    ],
)
def test_errors_map_to_types(
    status: int, code: str, error_type: type[Exception], sleeps: list[float]
) -> None:
    client, seen = make(lambda r: fail(status, code, "explained"))
    with pytest.raises(error_type) as caught:
        client.get_fixture("ev_q7mxk2r4bt9a")
    error = caught.value
    assert isinstance(error, fixtureodds.APIError)
    assert error.status_code == status
    assert error.code == code
    assert error.message == "explained"
    assert str(error) == f"{status} {code}: explained"
    assert len(seen) == 1 and sleeps == []


def test_non_json_error_body() -> None:
    client, _ = make(lambda r: httpx.Response(403, text="error code: 1010"))
    with pytest.raises(PermissionDeniedError) as caught:
        client.list_sites()
    assert caught.value.code == "http_403"
    assert caught.value.message == "error code: 1010"
    assert caught.value.body is None


def test_html_error_body_is_not_echoed() -> None:
    client, _ = make(lambda r: httpx.Response(502, text="<html>Bad gateway</html>"), max_retries=0)
    with pytest.raises(InternalServerError) as caught:
        client.list_sites()
    assert caught.value.message == "Bad Gateway"


def test_success_without_json_is_an_error() -> None:
    client, _ = make(lambda r: httpx.Response(200, text="<html>challenge</html>"))
    with pytest.raises(fixtureodds.APIError) as caught:
        client.list_sites()
    assert caught.value.code == "invalid_response"


# Retries


def test_server_errors_are_retried(sleeps: list[float]) -> None:
    replies = iter(
        [httpx.Response(503), fail(500, "internal"), ok([{"code": "1xbet", "name": "1xBet"}])]
    )
    client, seen = make(lambda r: next(replies))
    assert client.list_sites() == [{"code": "1xbet", "name": "1xBet"}]
    assert len(seen) == 3
    assert len(sleeps) == 2 and all(0 < s <= 8 for s in sleeps)


def test_retries_stop_at_max_retries(sleeps: list[float]) -> None:
    client, seen = make(lambda r: httpx.Response(503), max_retries=1)
    with pytest.raises(InternalServerError):
        client.list_sites()
    assert len(seen) == 2 and len(sleeps) == 1


def test_minute_limit_waits_retry_after(sleeps: list[float]) -> None:
    replies = iter([fail(429, "rate_limited", scope="minute", retryAfter=7), ok([])])
    client, seen = make(lambda r: next(replies))
    assert client.list_sites() == []
    assert sleeps == [7.0] and len(seen) == 2


def test_retry_after_header_is_used(sleeps: list[float]) -> None:
    limited = httpx.Response(
        429,
        headers={"retry-after": "3"},
        json={"error": {"code": "rate_limited", "message": "slow"}},
    )
    replies = iter([limited, ok([])])
    client, _ = make(lambda r: next(replies))
    client.list_sites()
    assert sleeps == [3.0]


def test_daily_quota_is_not_retried(sleeps: list[float]) -> None:
    client, seen = make(lambda r: fail(429, "rate_limited", scope="day", retryAfter=3600))
    with pytest.raises(RateLimitError) as caught:
        client.list_sites()
    assert caught.value.scope == "day"
    assert caught.value.retry_after == 3600
    assert len(seen) == 1 and sleeps == []


def test_long_waits_are_not_retried(sleeps: list[float]) -> None:
    client, seen = make(lambda r: fail(429, "rate_limited", scope="minute", retryAfter=120))
    with pytest.raises(RateLimitError):
        client.list_sites()
    assert len(seen) == 1 and sleeps == []


def test_connection_errors_are_retried_then_raised(sleeps: list[float]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client, seen = make(handler)
    with pytest.raises(APIConnectionError, match="Could not reach"):
        client.list_sites()
    assert len(seen) == 3 and len(sleeps) == 2


def test_timeouts_raise_timeout_error(sleeps: list[float]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client, _ = make(handler, max_retries=0)
    with pytest.raises(fixtureodds.APITimeoutError):
        client.list_sites()


def test_context_manager_closes_own_client() -> None:
    with FixtureOdds("demo") as client:
        assert not client._http.is_closed
    assert client._http.is_closed


def test_shared_http_client_is_left_open() -> None:
    http = httpx.Client(transport=httpx.MockTransport(lambda r: ok([])))
    with FixtureOdds("demo", http_client=http):
        pass
    assert not http.is_closed


def test_page_repr_and_meta() -> None:
    client, _ = make(lambda r: ok([FIXTURE], {"site": "1xbet", "count": 1, "nextCursor": "abc"}))
    page = client.list_fixtures()
    assert page.meta["count"] == 1
    assert page.next_cursor == "abc"
    assert repr(page) == "Page(items=1, next_cursor='abc')"
    assert json.loads(json.dumps(page.data)) == [FIXTURE]
