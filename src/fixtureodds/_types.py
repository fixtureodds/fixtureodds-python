"""Response shapes of the FixtureOdds API.

They are TypedDicts: responses stay plain dicts (easy to print, store or load into pandas) while
editors and type checkers know their keys. Keys are the API's own camelCase names, as in the
API reference at https://fixtureodds.com/docs/api.
"""

from __future__ import annotations

from typing import Literal, TypedDict

Family = str
"""A statistic family: ``fouls``, ``offsides``, ``shots``, ``shots_on_target``, ``corners`` or
``yellow_cards``."""

OddsFormat = Literal["decimal", "american", "fractional"]

Price = float | str | None
"""Decimal odds as a number (``1.857``); american (``"-117"``) or fractional (``"6/7"``) as a
string; ``None`` when the market is closed."""

FixtureStatus = Literal["scheduled", "live", "finished", "removed"]


class Site(TypedDict):
    code: str
    """The code used in URLs and in ``site`` arguments, e.g. ``1xbet``."""
    name: str


class League(TypedDict):
    id: str
    name: str
    country: str | None


class FixtureLeague(TypedDict):
    id: str
    name: str


class Fixture(TypedDict):
    id: str
    league: FixtureLeague | None
    home: str
    away: str
    startsAt: str
    """Kick-off, ISO 8601 in UTC."""
    status: FixtureStatus
    families: list[Family]
    """Statistic families with open markets."""
    pricedAt: str | None
    """When prices were last refreshed."""


class Selection(TypedDict):
    id: int
    name: str
    """As the bookmaker writes it."""
    line: float | None
    """The line (handicap or total), e.g. ``24.5``."""
    price: Price
    blocked: bool
    """The bookmaker has suspended this selection."""
    updatedAt: str | None


class Market(TypedDict):
    name: str
    """As the bookmaker writes it."""
    family: Family | None
    period: int | None
    """0 = full match, 1 = first half, 2 = second half."""
    isCombo: bool
    selections: list[Selection]


class StatsMarket(TypedDict):
    name: str
    isCombo: bool
    selections: list[Selection]


class StatsPeriod(TypedDict):
    period: int | None
    markets: list[StatsMarket]


class StatsFamily(TypedDict):
    family: Family
    periods: list[StatsPeriod]


class PricePoint(TypedDict):
    ts: str
    price: Price
    blocked: bool


class PriceChange(PricePoint):
    selectionId: int


class PlanFeatures(TypedDict, total=False):
    mcp: bool
    historyDays: int
    combos: bool
    live: bool
    providers: str | list[str]


class Plan(TypedDict):
    code: str
    name: str
    kind: Literal["trial", "subscription"]
    priceUsd: str
    """Price in US dollars, paid as the same amount of USDT."""
    periodDays: int
    dailyQuota: int
    perMinuteLimit: int
    features: PlanFeatures


class CoverageLeague(TypedDict):
    name: str
    country: str | None
    featured: bool


class SiteCoverage(TypedDict):
    code: str
    name: str
    leagues: int
    featuredLeagues: int
    upcomingFixtures: int
    fixturesWithStatMarkets: int
    lastPricedAt: str | None
    leagueList: list[CoverageLeague]


class Coverage(TypedDict):
    generatedAt: str
    sites: list[SiteCoverage]
