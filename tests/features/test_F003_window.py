"""Feature tests of F003: trading window rule."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from orderguard.domain import Order, Side, check
from orderguard.testing import default_rules, demo_account

pytestmark = pytest.mark.feature("F003")


def _order() -> Order:
    return Order(
        instrument="EURUSD", side=Side.BUY, lots=Decimal("2"), stop_loss_pips=Decimal("30")
    )


def _codes(at: datetime, **rule_overrides: str) -> list[str]:
    decision = check(demo_account(), _order(), at, default_rules(**rule_overrides))
    return [r.code.value for r in decision.reasons]


def test_default_window_boundaries() -> None:
    assert _codes(datetime(2026, 12, 4, 20, 59, tzinfo=UTC)) == []
    assert _codes(datetime(2026, 12, 4, 21, 0, tzinfo=UTC)) == ["OUTSIDE_TRADING_WINDOW"]
    assert _codes(datetime(2026, 12, 6, 23, 0, tzinfo=UTC)) == []


def test_offset_is_converted() -> None:
    at = datetime(2026, 12, 4, 22, 0, tzinfo=timezone(timedelta(hours=1)))
    assert _codes(at) == ["OUTSIDE_TRADING_WINDOW"]


def test_wrapping_period_message() -> None:
    rules = default_rules(closed_from="sunday 22:00", closed_until="monday 01:00", timezone="UTC")
    decision = check(demo_account(), _order(), datetime(2026, 12, 7, 0, 30, tzinfo=UTC), rules)
    assert decision.reasons[0].message == (
        "trading window is closed from Sunday 22:00 to Monday 01:00 UTC"
    )


def test_time_zone_database() -> None:
    kwargs = {"closed_from": "friday 21:00", "closed_until": "sunday 23:00"}
    at = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
    assert _codes(at, timezone="Europe/Prague", **kwargs) == ["OUTSIDE_TRADING_WINDOW"]
