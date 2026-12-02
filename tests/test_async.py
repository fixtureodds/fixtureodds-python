from __future__ import annotations

from typing import Any

import httpx
import pytest

from fixtureodds import AsyncFixtureOdds, NotFoundError, RateLimitError, _base

QUOTA = {
    "x-ratelimit-limit": "100",
    "x-ratelimit-remaining": "42",
    "x-ratelimit-reset": "1796256000",
}


def ok(data: Any, meta: dict[str, Any] | None = None) -> httpx.Response:
    return httpx.Response(200, json={"data": data, "meta": meta or {}}, headers=QUOTA)


def make(handler: Any, **options: Any) -> tuple[AsyncFixtureOdds, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return AsyncFixtureOdds("fo_live_test", http_client=http, **options), seen


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_base, "backoff", lambda attempt: 0.0)


async def test_list_and_get() -> None:
    fixture = {"id": "ev_q7mxk2r4bt9a", "home": "A", "away": "B"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/fixtures"):
            return ok([fixture], {"nextCursor": None})
        return ok(fixture)

    client, seen = make(handler)
    page = await client.list_fixtures(family="corners")
    assert page.data == [fixture]
    assert await client.get_fixture("ev_q7mxk2r4bt9a") == fixture
    assert seen[0].url.params["family"] == "corners"
    assert seen[1].url.path == "/api/v1/1xbet/fixtures/ev_q7mxk2r4bt9a"
    assert client.rate_limit is not None and client.rate_limit.remaining == 42


async def test_async_iteration_follows_the_cursor() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        cursor = request.url.params.get("cursor")
        if cursor is None:
            return ok([{"selectionId": 1}], {"nextCursor": "p2"})
        if cursor == "p2":
            return ok([{"selectionId": 2}], {"nextCursor": "p3"})
        return ok([{"selectionId": 3}], {"nextCursor": None})

    client, seen = make(handler)
    changes = [c async for c in client.iter_fixture_history("ev_q7mxk2r4bt9a", family="fouls")]
    assert [c["selectionId"] for c in changes] == [1, 2, 3]
    assert len(seen) == 3


async def test_errors_and_retries() -> None:
    replies = iter([httpx.Response(502), ok([])])
    client, seen = make(lambda r: next(replies))
    assert await client.list_sites() == []
    assert len(seen) == 2

    client, _ = make(
        lambda r: httpx.Response(
            404, json={"error": {"code": "fixture_not_found", "message": "No such fixture."}}
        )
    )
    with pytest.raises(NotFoundError) as caught:
        await client.get_stats("ev_q7mxk2r4bt9a")
    assert caught.value.code == "fixture_not_found"

    client, seen = make(
        lambda r: httpx.Response(
            429,
            json={
                "error": {
                    "code": "rate_limited",
                    "message": "Daily quota",
                    "scope": "day",
                    "retryAfter": 10,
                }
            },
        )
    )
    with pytest.raises(RateLimitError):
        await client.list_sites()
    assert len(seen) == 1


async def test_context_manager() -> None:
    async with AsyncFixtureOdds("demo") as client:
        assert not client._http.is_closed
    assert client._http.is_closed


async def test_public_endpoints() -> None:
    client, seen = make(
        lambda r: httpx.Response(200, json={"plans": [], "generatedAt": "x", "sites": []})
    )
    assert await client.list_plans() == []
    assert (await client.get_coverage())["sites"] == []
    assert all("authorization" not in r.headers for r in seen)
