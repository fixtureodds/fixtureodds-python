from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator, Callable, Iterator, Sequence, TypeVar, cast

import httpx

from . import _base as b
from ._base import Page, RateLimit, Request, TimeValue
from ._errors import APIConnectionError, APIError, APITimeoutError, error_from_response
from ._types import (
    Coverage,
    Fixture,
    League,
    Market,
    OddsFormat,
    Plan,
    PriceChange,
    PricePoint,
    Site,
    StatsFamily,
)

T = TypeVar("T")

__all__ = ["AsyncFixtureOdds", "FixtureOdds"]


class _Options:
    def __init__(
        self,
        api_key: str | None,
        site: str,
        base_url: str | None,
        max_retries: int,
    ) -> None:
        self.api_key = b.resolve_api_key(api_key)
        self.site = site
        self.base_url = b.resolve_base_url(base_url)
        self.max_retries = max(0, max_retries)
        self.rate_limit: RateLimit | None = None

    def _site(self, site: str | None) -> str:
        return site or self.site

    def _prepare(self, request: Request) -> tuple[str, dict[str, str]]:
        return self.base_url + request.path, b.headers_for(self.api_key if request.auth else None)

    def _handle(self, response: httpx.Response, request: Request) -> Any:
        if request.auth:
            self.rate_limit = b.rate_limit_from(response) or self.rate_limit
        if not response.is_success:
            raise error_from_response(response)
        try:
            return response.json()
        except ValueError:
            raise APIError(
                "The response was not JSON.", response=response, code="invalid_response", body=None
            ) from None


def _transport_error(error: httpx.TransportError) -> APIConnectionError:
    if isinstance(error, httpx.TimeoutException):
        return APITimeoutError(f"Request timed out: {error}")
    return APIConnectionError(f"Could not reach the FixtureOdds API: {error}")


class FixtureOdds(_Options):
    """Client for the FixtureOdds API.

    ::

        from fixtureodds import FixtureOdds

        client = FixtureOdds()  # reads FIXTUREODDS_API_KEY; FixtureOdds(api_key="demo") to try it
        for fixture in client.list_fixtures(family="corners", limit=5):
            print(fixture["home"], "v", fixture["away"])

    ``site`` is the bookmaker every call uses unless a call passes its own (default ``1xbet``).
    Server errors, network errors and per-minute rate limits are retried ``max_retries`` times.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        site: str = b.DEFAULT_SITE,
        base_url: str | None = None,
        timeout: float | httpx.Timeout = b.DEFAULT_TIMEOUT,
        max_retries: int = b.DEFAULT_MAX_RETRIES,
        http_client: httpx.Client | None = None,
    ) -> None:
        super().__init__(api_key, site, base_url, max_retries)
        self._owns_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client(timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> FixtureOdds:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, request: Request) -> Any:
        url, headers = self._prepare(request)
        attempt = 0
        while True:
            try:
                response = self._http.get(url, params=request.params, headers=headers)
                return self._handle(response, request)
            except httpx.TransportError as error:
                failure: Exception = _transport_error(error)
            except APIError as error:
                failure = error
            wait = b.retry_wait(failure, attempt) if attempt < self.max_retries else None
            if wait is None:
                raise failure
            attempt += 1
            time.sleep(wait)

    def _paginate(self, fetch: Callable[[str | None], Page[T]]) -> Iterator[T]:
        cursor: str | None = None
        while True:
            page = fetch(cursor)
            yield from page.data
            cursor = page.next_cursor
            if cursor is None:
                return

    # Sites

    def list_sites(self) -> list[Site]:
        """The sites (bookmakers) your plan covers."""
        return cast("list[Site]", self._get(b.list_sites())["data"])

    def list_leagues(self, *, site: str | None = None) -> list[League]:
        """The leagues tracked on a site, by name."""
        return cast("list[League]", self._get(b.list_leagues(self._site(site)))["data"])

    # Fixtures

    def list_fixtures(
        self,
        *,
        site: str | None = None,
        league: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        status: str | Sequence[str] | None = None,
        family: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> Page[Fixture]:
        """One page of fixtures, by kick-off time. ``from_`` and ``to`` bound the kick-off (a naive
        datetime is read as UTC); ``status`` defaults to scheduled and live matches; ``family``
        keeps fixtures with open markets of that statistic family."""
        body = self._get(
            b.list_fixtures(
                self._site(site),
                league=league,
                from_=from_,
                to=to,
                status=status,
                family=family,
                limit=limit,
                cursor=cursor,
            )
        )
        return Page(body["data"], body["meta"])

    def iter_fixtures(
        self,
        *,
        site: str | None = None,
        league: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        status: str | Sequence[str] | None = None,
        family: str | None = None,
        limit: int | None = None,
    ) -> Iterator[Fixture]:
        """Every fixture matching the filters, following the cursor. ``limit`` is the page size."""
        return self._paginate(
            lambda cursor: self.list_fixtures(
                site=site,
                league=league,
                from_=from_,
                to=to,
                status=status,
                family=family,
                limit=limit,
                cursor=cursor,
            ),
        )

    def get_fixture(self, fixture: str, *, site: str | None = None) -> Fixture:
        """One fixture by id (``ev_...``)."""
        return cast("Fixture", self._get(b.get_fixture(self._site(site), fixture))["data"])

    # Prices

    def get_markets(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        period: int | None = None,
        include_closed: bool | None = None,
        format: OddsFormat | None = None,
    ) -> list[Market]:
        """Current prices of a fixture, grouped by market in the bookmaker's order. ``period``: 0
        full match, 1 first half, 2 second half."""
        request = b.prices(
            self._site(site),
            fixture,
            "markets",
            family=family,
            period=period,
            include_closed=include_closed,
            format=format,
        )
        return cast("list[Market]", self._get(request)["data"])

    def get_stats(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        period: int | None = None,
        include_closed: bool | None = None,
        format: OddsFormat | None = None,
    ) -> list[StatsFamily]:
        """Current prices of the statistic markets only, grouped by family and then by period."""
        request = b.prices(
            self._site(site),
            fixture,
            "stats",
            family=family,
            period=period,
            include_closed=include_closed,
            format=format,
        )
        return cast("list[StatsFamily]", self._get(request)["data"])

    # History

    def get_fixture_history(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        since: TimeValue = None,
        limit: int | None = None,
        cursor: str | None = None,
        format: OddsFormat | None = None,
    ) -> Page[PriceChange]:
        """One page of a fixture's price changes, oldest first, from ``since`` (default: as far back
        as your plan's history goes)."""
        request = b.get_fixture_history(
            self._site(site),
            fixture,
            family=family,
            since=since,
            limit=limit,
            cursor=cursor,
            format=format,
        )
        body = self._get(request)
        return Page(body["data"], body["meta"])

    def iter_fixture_history(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        since: TimeValue = None,
        limit: int | None = None,
        format: OddsFormat | None = None,
    ) -> Iterator[PriceChange]:
        """Every price change of a fixture, following the cursor."""
        return self._paginate(
            lambda cursor: self.get_fixture_history(
                fixture,
                site=site,
                family=family,
                since=since,
                limit=limit,
                cursor=cursor,
                format=format,
            ),
        )

    def get_selection_history(
        self,
        selection: int,
        *,
        site: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        limit: int | None = None,
        cursor: str | None = None,
        format: OddsFormat | None = None,
    ) -> Page[PricePoint]:
        """One page of a selection's price history, oldest first. Selection ids come from
        ``get_markets`` and ``get_stats``."""
        request = b.get_selection_history(
            self._site(site),
            selection,
            from_=from_,
            to=to,
            limit=limit,
            cursor=cursor,
            format=format,
        )
        body = self._get(request)
        return Page(body["data"], body["meta"])

    def iter_selection_history(
        self,
        selection: int,
        *,
        site: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        limit: int | None = None,
        format: OddsFormat | None = None,
    ) -> Iterator[PricePoint]:
        """A selection's whole price history in the window, following the cursor."""
        return self._paginate(
            lambda cursor: self.get_selection_history(
                selection,
                site=site,
                from_=from_,
                to=to,
                limit=limit,
                cursor=cursor,
                format=format,
            ),
        )

    # Public, no key used

    def list_plans(self) -> list[Plan]:
        """The plans on sale, with their quotas and features."""
        return cast("list[Plan]", self._get(b.list_plans())["plans"])

    def get_coverage(self) -> Coverage:
        """Every site with its tracked leagues and upcoming fixture counts."""
        return cast("Coverage", self._get(b.get_coverage()))


class AsyncFixtureOdds(_Options):
    """The asyncio version of :class:`FixtureOdds`, with the same methods as coroutines and the
    ``iter_*`` methods as async iterators::

        async with AsyncFixtureOdds() as client:
            async for fixture in client.iter_fixtures(family="fouls"):
                ...
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        site: str = b.DEFAULT_SITE,
        base_url: str | None = None,
        timeout: float | httpx.Timeout = b.DEFAULT_TIMEOUT,
        max_retries: int = b.DEFAULT_MAX_RETRIES,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(api_key, site, base_url, max_retries)
        self._owns_client = http_client is None
        self._http = http_client if http_client is not None else httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> AsyncFixtureOdds:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _get(self, request: Request) -> Any:
        url, headers = self._prepare(request)
        attempt = 0
        while True:
            try:
                response = await self._http.get(url, params=request.params, headers=headers)
                return self._handle(response, request)
            except httpx.TransportError as error:
                failure: Exception = _transport_error(error)
            except APIError as error:
                failure = error
            wait = b.retry_wait(failure, attempt) if attempt < self.max_retries else None
            if wait is None:
                raise failure
            attempt += 1
            await asyncio.sleep(wait)

    async def _paginate(self, fetch: Callable[[str | None], Any]) -> AsyncIterator[Any]:
        cursor: str | None = None
        while True:
            page = await fetch(cursor)
            for item in page.data:
                yield item
            cursor = page.next_cursor
            if cursor is None:
                return

    async def list_sites(self) -> list[Site]:
        """The sites (bookmakers) your plan covers."""
        return cast("list[Site]", (await self._get(b.list_sites()))["data"])

    async def list_leagues(self, *, site: str | None = None) -> list[League]:
        """The leagues tracked on a site, by name."""
        return cast("list[League]", (await self._get(b.list_leagues(self._site(site))))["data"])

    async def list_fixtures(
        self,
        *,
        site: str | None = None,
        league: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        status: str | Sequence[str] | None = None,
        family: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> Page[Fixture]:
        """One page of fixtures, by kick-off time. See :meth:`FixtureOdds.list_fixtures`."""
        body = await self._get(
            b.list_fixtures(
                self._site(site),
                league=league,
                from_=from_,
                to=to,
                status=status,
                family=family,
                limit=limit,
                cursor=cursor,
            )
        )
        return Page(body["data"], body["meta"])

    def iter_fixtures(
        self,
        *,
        site: str | None = None,
        league: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        status: str | Sequence[str] | None = None,
        family: str | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[Fixture]:
        """Every fixture matching the filters, following the cursor."""
        return self._paginate(
            lambda cursor: self.list_fixtures(
                site=site,
                league=league,
                from_=from_,
                to=to,
                status=status,
                family=family,
                limit=limit,
                cursor=cursor,
            )
        )

    async def get_fixture(self, fixture: str, *, site: str | None = None) -> Fixture:
        """One fixture by id (``ev_...``)."""
        return cast("Fixture", (await self._get(b.get_fixture(self._site(site), fixture)))["data"])

    async def get_markets(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        period: int | None = None,
        include_closed: bool | None = None,
        format: OddsFormat | None = None,
    ) -> list[Market]:
        """Current prices of a fixture, grouped by market."""
        request = b.prices(
            self._site(site),
            fixture,
            "markets",
            family=family,
            period=period,
            include_closed=include_closed,
            format=format,
        )
        return cast("list[Market]", (await self._get(request))["data"])

    async def get_stats(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        period: int | None = None,
        include_closed: bool | None = None,
        format: OddsFormat | None = None,
    ) -> list[StatsFamily]:
        """Current prices of the statistic markets, grouped by family and period."""
        request = b.prices(
            self._site(site),
            fixture,
            "stats",
            family=family,
            period=period,
            include_closed=include_closed,
            format=format,
        )
        return cast("list[StatsFamily]", (await self._get(request))["data"])

    async def get_fixture_history(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        since: TimeValue = None,
        limit: int | None = None,
        cursor: str | None = None,
        format: OddsFormat | None = None,
    ) -> Page[PriceChange]:
        """One page of a fixture's price changes, oldest first."""
        request = b.get_fixture_history(
            self._site(site),
            fixture,
            family=family,
            since=since,
            limit=limit,
            cursor=cursor,
            format=format,
        )
        body = await self._get(request)
        return Page(body["data"], body["meta"])

    def iter_fixture_history(
        self,
        fixture: str,
        *,
        site: str | None = None,
        family: str | None = None,
        since: TimeValue = None,
        limit: int | None = None,
        format: OddsFormat | None = None,
    ) -> AsyncIterator[PriceChange]:
        """Every price change of a fixture, following the cursor."""
        return self._paginate(
            lambda cursor: self.get_fixture_history(
                fixture,
                site=site,
                family=family,
                since=since,
                limit=limit,
                cursor=cursor,
                format=format,
            )
        )

    async def get_selection_history(
        self,
        selection: int,
        *,
        site: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        limit: int | None = None,
        cursor: str | None = None,
        format: OddsFormat | None = None,
    ) -> Page[PricePoint]:
        """One page of a selection's price history, oldest first."""
        request = b.get_selection_history(
            self._site(site),
            selection,
            from_=from_,
            to=to,
            limit=limit,
            cursor=cursor,
            format=format,
        )
        body = await self._get(request)
        return Page(body["data"], body["meta"])

    def iter_selection_history(
        self,
        selection: int,
        *,
        site: str | None = None,
        from_: TimeValue = None,
        to: TimeValue = None,
        limit: int | None = None,
        format: OddsFormat | None = None,
    ) -> AsyncIterator[PricePoint]:
        """A selection's whole price history in the window, following the cursor."""
        return self._paginate(
            lambda cursor: self.get_selection_history(
                selection,
                site=site,
                from_=from_,
                to=to,
                limit=limit,
                cursor=cursor,
                format=format,
            )
        )

    async def list_plans(self) -> list[Plan]:
        """The plans on sale, with their quotas and features."""
        return cast("list[Plan]", (await self._get(b.list_plans()))["plans"])

    async def get_coverage(self) -> Coverage:
        """Every site with its tracked leagues and upcoming fixture counts."""
        return cast("Coverage", await self._get(b.get_coverage()))
