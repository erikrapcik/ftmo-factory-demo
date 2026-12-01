# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area RULES: daily loss, risk per order, decimals, configured limits (F002).

The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from orderguard.domain import Decision, Order, Side, check
from orderguard.testing import default_rules, demo_account

WEDNESDAY = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


def order(
    instrument: str = "EURUSD",
    lots: str = "2",
    stop_loss_pips: str | None = "30",
    side: str = "buy",
) -> Order:
    return Order(
        instrument=instrument,
        side=Side(side),
        lots=Decimal(lots),
        stop_loss_pips=None if stop_loss_pips is None else Decimal(stop_loss_pips),
    )


def reasons(decision: Decision) -> list[tuple[str, str]]:
    return [(reason.code, reason.message) for reason in decision.reasons]


def codes(decision: Decision) -> list[str]:
    return [code for code, _ in reasons(decision)]


# REQ-RULES-005: daily loss limit


@pytest.mark.req("REQ-RULES-005")
def test_loss_well_below_the_limit() -> None:
    account = demo_account(realized_loss_today=Decimal("1200.00"))
    assert check(account, order(), WEDNESDAY, default_rules()).accepted is True


@pytest.mark.req("REQ-RULES-005")
def test_loss_just_below_the_limit() -> None:
    account = demo_account(realized_loss_today=Decimal("4999.99"))
    assert check(account, order(), WEDNESDAY, default_rules()).accepted is True


@pytest.mark.req("REQ-RULES-005")
def test_loss_equal_to_the_limit() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    decision = check(account, order(), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [
        (
            "DAILY_LOSS_LIMIT_REACHED",
            "realized loss today 5000.00 USD reached daily limit 5000.00 USD",
        )
    ]


@pytest.mark.req("REQ-RULES-005")
def test_loss_above_the_limit() -> None:
    account = demo_account(realized_loss_today=Decimal("6100.00"))
    decision = check(account, order(lots="0.1", stop_loss_pips="10"), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [
        (
            "DAILY_LOSS_LIMIT_REACHED",
            "realized loss today 6100.00 USD reached daily limit 5000.00 USD",
        )
    ]


# REQ-RULES-006: risk per order


@pytest.mark.req("REQ-RULES-006")
def test_risk_below_the_limit() -> None:
    decision = check(
        demo_account(), order(lots="2", stop_loss_pips="30"), WEDNESDAY, default_rules()
    )
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-006")
def test_risk_equal_to_the_limit() -> None:
    decision = check(
        demo_account(), order(lots="5", stop_loss_pips="20"), WEDNESDAY, default_rules()
    )
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-006")
def test_risk_above_the_limit() -> None:
    decision = check(
        demo_account(), order(lots="5", stop_loss_pips="30"), WEDNESDAY, default_rules()
    )
    assert decision.accepted is False
    assert reasons(decision) == [
        ("RISK_PER_TRADE_EXCEEDED", "risk 1500.00 USD exceeds limit 1000.00 USD")
    ]


@pytest.mark.req("REQ-RULES-006")
def test_risk_above_the_limit_with_another_pip_value() -> None:
    decision = check(
        demo_account(),
        order(instrument="USDJPY", lots="4", stop_loss_pips="40", side="sell"),
        WEDNESDAY,
        default_rules(),
    )
    assert decision.accepted is False
    assert reasons(decision) == [
        ("RISK_PER_TRADE_EXCEEDED", "risk 1040.00 USD exceeds limit 1000.00 USD")
    ]


@pytest.mark.req("REQ-RULES-006")
def test_no_risk_check_without_stop_loss() -> None:
    decision = check(
        demo_account(), order(lots="500", stop_loss_pips=None), WEDNESDAY, default_rules()
    )
    assert codes(decision) == ["STOP_LOSS_REQUIRED"]


@pytest.mark.req("REQ-RULES-006")
def test_no_risk_check_for_an_instrument_not_allowed() -> None:
    decision = check(
        demo_account(),
        order(instrument="BTCUSD", lots="500", stop_loss_pips="30"),
        WEDNESDAY,
        default_rules(),
    )
    assert codes(decision) == ["INSTRUMENT_NOT_ALLOWED"]


# REQ-RULES-008: exact decimal arithmetic


@pytest.mark.req("REQ-RULES-008")
def test_boundary_that_binary_floating_point_would_miss() -> None:
    account = demo_account(equity=Decimal("300.00"))
    decision = check(account, order(lots="0.1", stop_loss_pips="3"), WEDNESDAY, default_rules())
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-008")
def test_limit_with_more_than_two_decimals() -> None:
    account = demo_account(equity=Decimal("12345.67"))
    decision = check(account, order(lots="1", stop_loss_pips="12.346"), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [
        ("RISK_PER_TRADE_EXCEEDED", "risk 123.46 USD exceeds limit 123.46 USD")
    ]


@pytest.mark.req("REQ-RULES-008")
def test_risk_just_below_a_limit_with_more_than_two_decimals() -> None:
    account = demo_account(equity=Decimal("12345.67"))
    decision = check(account, order(lots="1", stop_loss_pips="12.345"), WEDNESDAY, default_rules())
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-008")
def test_half_up_rounding_in_messages() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.005"))
    decision = check(account, order(), WEDNESDAY, default_rules())
    assert reasons(decision) == [
        (
            "DAILY_LOSS_LIMIT_REACHED",
            "realized loss today 5000.01 USD reached daily limit 5000.00 USD",
        )
    ]


# REQ-RULES-009: limits from the rule configuration


@pytest.mark.req("REQ-RULES-009")
def test_higher_risk_percentage() -> None:
    rules = default_rules(max_risk_per_order_percent=Decimal("2"))
    decision = check(demo_account(), order(lots="5", stop_loss_pips="30"), WEDNESDAY, rules)
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-009")
def test_lower_risk_percentage() -> None:
    rules = default_rules(max_risk_per_order_percent=Decimal("0.5"))
    decision = check(demo_account(), order(lots="2", stop_loss_pips="30"), WEDNESDAY, rules)
    assert decision.accepted is False
    assert reasons(decision) == [
        ("RISK_PER_TRADE_EXCEEDED", "risk 600.00 USD exceeds limit 500.00 USD")
    ]


@pytest.mark.req("REQ-RULES-009")
def test_higher_daily_loss_percentage() -> None:
    rules = default_rules(daily_loss_limit_percent=Decimal("10"))
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    assert check(account, order(), WEDNESDAY, rules).accepted is True


@pytest.mark.req("REQ-RULES-009")
def test_different_pip_value() -> None:
    rules = default_rules(instruments={"EURUSD": Decimal("10.00"), "USDJPY": Decimal("5.00")})
    decision = check(
        demo_account(),
        order(instrument="USDJPY", lots="4", stop_loss_pips="40", side="sell"),
        WEDNESDAY,
        rules,
    )
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-009")
def test_different_instrument_list() -> None:
    rules = default_rules(instruments={"EURUSD": Decimal("10.00"), "BTCUSD": Decimal("1.00")})
    btc = check(
        demo_account(), order(instrument="BTCUSD", lots="1", stop_loss_pips="25"), WEDNESDAY, rules
    )
    gbp = check(
        demo_account(), order(instrument="GBPUSD", lots="1", stop_loss_pips="25"), WEDNESDAY, rules
    )
    assert btc.accepted is True
    assert gbp.accepted is False
    assert codes(gbp) == ["INSTRUMENT_NOT_ALLOWED"]
