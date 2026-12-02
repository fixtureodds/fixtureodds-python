"""Calls the real API with the demo key. Run with FIXTUREODDS_LIVE=1 pytest tests/test_live.py.

The demo key allows 10 requests a minute, so this file stays under that.
"""

from __future__ import annotations

import os

import pytest

from fixtureodds import FixtureOdds, PermissionDeniedError

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("FIXTUREODDS_LIVE") != "1", reason="set FIXTUREODDS_LIVE=1"),
]


def test_demo_key_end_to_end() -> None:
    with FixtureOdds("demo") as client:
        assert [s["code"] for s in client.list_sites()] == ["1xbet"]

        fixtures = list(client.iter_fixtures(limit=2))
        assert 1 <= len(fixtures) <= 5
        fixture = next(f for f in fixtures if f["families"])
        assert client.rate_limit is not None and client.rate_limit.demo

        stats = client.get_stats(fixture["id"], family=fixture["families"][0])
        assert stats and stats[0]["family"] == fixture["families"][0]
        selection = stats[0]["periods"][0]["markets"][0]["selections"][0]

        history = client.get_selection_history(selection["id"])
        assert history.meta["selection"] == selection["id"]

        with pytest.raises(PermissionDeniedError) as caught:
            client.get_fixture("ev_aaaaaaaaaaaa")
        assert caught.value.code in {"demo_limited", "fixture_not_found"}

        assert any(p["code"] == "pro" for p in client.list_plans())
