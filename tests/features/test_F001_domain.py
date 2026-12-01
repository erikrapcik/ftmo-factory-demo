"""Feature tests of F001: both rules together, display helper, builders."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from orderguard.domain import Order, ReasonCode, Side, check, display_amount
from orderguard.testing import default_rules, demo_account

AT = datetime(2026, 12, 2, 10, tzinfo=UTC)


@pytest.mark.feature("F001")
def test_both_rules_reported_in_fixed_order() -> None:
    order = Order("BTCUSD", Side.BUY, Decimal("1"), None)
    decision = check(demo_account(), order, AT, default_rules())
    assert decision.accepted is False
    assert [r.code for r in decision.reasons] == [
        ReasonCode.STOP_LOSS_REQUIRED,
        ReasonCode.INSTRUMENT_NOT_ALLOWED,
    ]


@pytest.mark.feature("F001")
def test_reason_code_value_equals_name() -> None:
    assert all(code.value == code.name for code in ReasonCode)
    assert len(ReasonCode) == 5


@pytest.mark.feature("F001")
@pytest.mark.parametrize(
    ("amount", "shown"),
    [
        (Decimal("1500"), "1500.00"),
        (Decimal("123.455"), "123.46"),
        (Decimal("123.454"), "123.45"),
        (Decimal("1234567.5"), "1234567.50"),
    ],
)
def test_display_amount(amount: Decimal, shown: str) -> None:
    assert display_amount(amount) == shown


@pytest.mark.feature("F001")
def test_builders_apply_overrides() -> None:
    assert demo_account(equity=Decimal("5")).equity == Decimal("5")
    rules = default_rules(closed_from="monday 08:30", timezone="Europe/Prague")
    assert rules.trading_window.closed_from.weekday == 0
    assert rules.trading_window.closed_from.at.minute == 30
    assert rules.trading_window.timezone == "Europe/Prague"
    assert default_rules(instruments={"XAUUSD": Decimal("1")}).instruments == {
        "XAUUSD": Decimal("1")
    }
