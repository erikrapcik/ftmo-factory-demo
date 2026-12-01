"""Feature tests of F002: daily loss limit and risk per order."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from orderguard.domain import Order, ReasonCode, Side, check
from orderguard.testing import default_rules, demo_account

AT = datetime(2026, 12, 2, 10, tzinfo=UTC)


def _order(instrument: str, lots: str, pips: str | None) -> Order:
    return Order(instrument, Side.BUY, Decimal(lots), None if pips is None else Decimal(pips))


@pytest.mark.feature("F002")
def test_both_limits_reported_loss_first() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    decision = check(account, _order("EURUSD", "5", "30"), AT, default_rules())
    assert [r.code for r in decision.reasons] == [
        ReasonCode.DAILY_LOSS_LIMIT_REACHED,
        ReasonCode.RISK_PER_TRADE_EXCEEDED,
    ]


@pytest.mark.feature("F002")
def test_zero_stop_loss_skips_risk_rule() -> None:
    decision = check(demo_account(), _order("EURUSD", "500", "0"), AT, default_rules())
    assert [r.code for r in decision.reasons] == [ReasonCode.STOP_LOSS_REQUIRED]


@pytest.mark.feature("F002")
def test_daily_limit_uses_start_of_day_equity() -> None:
    account = demo_account(
        equity=Decimal("50000.00"),
        start_of_day_equity=Decimal("100000.00"),
        realized_loss_today=Decimal("4999.99"),
    )
    assert check(account, _order("EURUSD", "1", "10"), AT, default_rules()).accepted
