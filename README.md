# FixtureOdds for Python

The official Python client for the [FixtureOdds](https://fixtureodds.com) API: bookmaker odds for football stat markets (fouls, offsides, shots, shots on target, corners and cards: match totals, team totals, handicaps and halves), with every price change stored.

```bash
pip install fixtureodds
```

Python 3.10 or later. Its only dependency is [httpx](https://www.python-httpx.org).

## Quick start

```python
from fixtureodds import FixtureOdds

client = FixtureOdds(api_key="demo")  # works without an account

for fixture in client.list_fixtures(family="corners", limit=5):
    print(fixture["startsAt"], fixture["home"], "v", fixture["away"])

    stats = client.get_stats(fixture["id"], family="corners", period=0)
    for market in stats[0]["periods"][0]["markets"]:
        if market["name"] == "Corners. Total":
            for selection in market["selections"][:4]:
                print("  ", selection["name"], selection["line"], "@", selection["price"])
```

```text
2026-12-02T17:00:00.000Z 1. Kaiserslautern v Freiburg
   Over 6.5 @ 1.1
   Over 7 @ 1.12
   Over 7.5 @ 1.22
   Over 8 @ 1.26
...
```

The `demo` key sees the next five upcoming fixtures with stat markets, with 7 days of price history, 10 requests a minute and 100 a day per IP address. For everything else, [start the free 3-day trial](https://fixtureodds.com/app/signup), create a key in the dashboard and keep it in your environment:

```bash
export FIXTUREODDS_API_KEY=fo_live_...
```

```python
client = FixtureOdds()  # reads FIXTUREODDS_API_KEY
```

## Sites

Each bookmaker is its own API, picked by its site code. Today that is `1xbet`, the default; [the sites page](https://fixtureodds.com/docs/sites) lists what is live. Set it once on the client, or per call:

```python
client = FixtureOdds(site="1xbet")
client.list_leagues(site="1xbet")
client.list_sites()  # the sites your plan covers
```

## Methods

Each method maps to one endpoint of the [API reference](https://fixtureodds.com/docs/api). Responses are plain dicts and lists with the API's own field names, typed with `TypedDict`s, so your editor completes them and `json.dumps` or `pandas.DataFrame` take them as they are.

| Method | Returns |
|---|---|
| `list_sites()` | Sites in your plan |
| `list_leagues(site=)` | Leagues tracked on a site |
| `list_fixtures(league=, from_=, to=, status=, family=, limit=, cursor=)` | A `Page` of fixtures, by kick-off |
| `iter_fixtures(...)` | Every matching fixture, following the cursor |
| `get_fixture(fixture)` | One fixture |
| `get_markets(fixture, family=, period=, include_closed=, format=)` | Current prices, grouped by market |
| `get_stats(fixture, family=, period=, include_closed=, format=)` | Stat markets only, by family and period |
| `get_fixture_history(fixture, family=, since=, limit=, cursor=, format=)` | A `Page` of the fixture's price changes, oldest first |
| `iter_fixture_history(...)` | All of them |
| `get_selection_history(selection, from_=, to=, limit=, cursor=, format=)` | A `Page` of one selection's price points |
| `iter_selection_history(...)` | All of them |
| `list_plans()` | Plans and prices (no key used) |
| `get_coverage()` | Leagues and fixture counts per site (no key used) |

`from_`, `to` and `since` take a `datetime`, a `date` or an ISO 8601 string; a datetime without a time zone is read as UTC. `format` is `"decimal"` (default), `"american"` or `"fractional"`. `period` is 0 for the full match, 1 for the first half, 2 for the second.

### How a line moved

```python
fixture = client.list_fixtures(family="fouls", limit=1)[0]
stats = client.get_stats(fixture["id"], family="fouls", period=0)
total = next(m for m in stats[0]["periods"][0]["markets"] if m["name"].endswith("Total"))
over = next(s for s in total["selections"] if s["name"].startswith("Over"))

for point in client.iter_selection_history(over["id"]):
    print(point["ts"], point["price"])
```

### Pages

List endpoints return a `Page`: iterate over it, index it, or read `page.data`, `page.meta`, `page.next_cursor` and `page.has_more`. The `iter_*` methods fetch the next pages as you go, and `limit` sets the page size.

## Errors

Every error derives from `fixtureodds.FixtureOddsError`. When the API answers with an error, you get an `APIError` subclass with `status_code`, `code` (the API's error code) and `message`:

| Status | Error | Example codes |
|---|---|---|
| 400 | `BadRequestError` | `invalid_request`, `invalid_cursor` |
| 401 | `AuthenticationError` | `missing_api_key`, `invalid_api_key` |
| 402 | `PaymentRequiredError` | `no_active_plan` |
| 403 | `PermissionDeniedError` | `site_not_in_plan`, `history_not_in_plan`, `demo_limited` |
| 404 | `NotFoundError` | `fixture_not_found`, `selection_not_found` |
| 429 | `RateLimitError` | `rate_limited`, with `scope` (`"minute"` or `"day"`) and `retry_after` seconds |
| 5xx | `InternalServerError` | |

`APIConnectionError` (and its subclass `APITimeoutError`) means no response came back.

```python
from fixtureodds import FixtureOdds, NotFoundError

try:
    client.get_fixture("ev_aaaaaaaaaaaa")
except NotFoundError as error:
    print(error.code, error.message)
```

## Retries and quota

Server errors, network errors and per-minute rate limits are retried twice by default, waiting as long as the API's `Retry-After` asks (up to 60 seconds) or backing off exponentially. Reaching the daily quota is not retried. Change it with `max_retries` (0 turns retries off) and the request timeout with `timeout` (seconds, default 30).

After each call, `client.rate_limit` holds your daily quota from the response headers: `limit`, `remaining`, `reset` (a UTC datetime) and `demo`.

## Async

`AsyncFixtureOdds` has the same methods as coroutines; the `iter_*` methods are async iterators.

```python
import asyncio
from fixtureodds import AsyncFixtureOdds


async def main() -> None:
    async with AsyncFixtureOdds() as client:
        async for fixture in client.iter_fixtures(family="shots_on_target"):
            print(fixture["home"], "v", fixture["away"])


asyncio.run(main())
```

## Configuration

| Option | Default | Environment |
|---|---|---|
| `api_key` | | `FIXTUREODDS_API_KEY` |
| `site` | `"1xbet"` | |
| `base_url` | `https://fixtureodds.com` | `FIXTUREODDS_BASE_URL` |
| `timeout` | `30` seconds | |
| `max_retries` | `2` | |
| `http_client` | a new `httpx.Client` | |

Pass your own `httpx.Client` (or `httpx.AsyncClient`) to set proxies, limits or event hooks; the client leaves it open when it closes. Use the client as a context manager, or call `close()`, to release its connections.

## AI agents

The same data is available to ChatGPT, Claude, Cursor and other agents through the [FixtureOdds MCP server](https://fixtureodds.com/docs/mcp). More examples are in [fixtureodds/examples](https://github.com/fixtureodds/examples).

## License

MIT. Use of the FixtureOdds API is governed by its [terms](https://fixtureodds.com/legal/terms). FixtureOdds is independent and not affiliated with, endorsed or sponsored by any bookmaker; bookmaker names only say where the prices come from. The data is information for analysis and software, not betting advice. For adults (18+).
