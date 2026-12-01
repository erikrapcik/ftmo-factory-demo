# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area RULES: trading window and order of reasons (feature F003).

The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from orderguard.domain import Decision, Order, Side, check
from orderguard.testing import default_rules, demo_account

WEDNESDAY = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
PLUS_ONE = timezone(timedelta(hours=1))
DEFAULT_WINDOW = "trading window is closed from Friday 21:00 to Sunday 23:00 UTC"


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


def utc(day: int, hour: int, minute: int) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


# REQ-RULES-004: trading window


@pytest.mark.req("REQ-RULES-004")
def test_friday_before_the_close() -> None:
    assert check(demo_account(), order(), utc(4, 20, 59), default_rules()).accepted is True


@pytest.mark.req("REQ-RULES-004")
def test_friday_at_the_close() -> None:
    decision = check(demo_account(), order(), utc(4, 21, 0), default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [("OUTSIDE_TRADING_WINDOW", DEFAULT_WINDOW)]


@pytest.mark.req("REQ-RULES-004")
def test_saturday_midday() -> None:
    decision = check(demo_account(), order(), utc(5, 12, 0), default_rules())
    assert decision.accepted is False
    assert codes(decision) == ["OUTSIDE_TRADING_WINDOW"]


@pytest.mark.req("REQ-RULES-004")
def test_sunday_before_the_reopen() -> None:
    decision = check(demo_account(), order(), utc(6, 22, 59), default_rules())
    assert decision.accepted is False
    assert codes(decision) == ["OUTSIDE_TRADING_WINDOW"]


@pytest.mark.req("REQ-RULES-004")
def test_sunday_at_the_reopen() -> None:
    assert check(demo_account(), order(), utc(6, 23, 0), default_rules()).accepted is True


@pytest.mark.req("REQ-RULES-004")
def test_request_time_with_an_offset_inside_the_period() -> None:
    at = datetime(2026, 12, 4, 22, 0, tzinfo=PLUS_ONE)
    decision = check(demo_account(), order(), at, default_rules())
    assert decision.accepted is False
    assert codes(decision) == ["OUTSIDE_TRADING_WINDOW"]


@pytest.mark.req("REQ-RULES-004")
def test_request_time_with_an_offset_outside_the_period() -> None:
    at = datetime(2026, 12, 4, 21, 59, tzinfo=PLUS_ONE)
    assert check(demo_account(), order(), at, default_rules()).accepted is True


@pytest.mark.req("REQ-RULES-004")
def test_period_wrapping_over_the_end_of_the_week() -> None:
    rules = default_rules(closed_from="sunday 22:00", closed_until="monday 01:00", timezone="UTC")
    times = [utc(6, 21, 59), utc(6, 22, 0), utc(7, 0, 59), utc(7, 1, 0), utc(5, 12, 0)]
    decisions = [check(demo_account(), order(), at, rules) for at in times]
    assert [d.accepted for d in decisions] == [True, False, False, True, True]
    message = "trading window is closed from Sunday 22:00 to Monday 01:00 UTC"
    for rejected in (decisions[1], decisions[2]):
        assert reasons(rejected) == [("OUTSIDE_TRADING_WINDOW", message)]


@pytest.mark.req("REQ-RULES-004")
def test_configured_time_zone() -> None:
    rules = default_rules(
        closed_from="friday 21:00", closed_until="sunday 23:00", timezone="Europe/Prague"
    )
    times = [utc(4, 19, 59), utc(4, 20, 0), utc(6, 21, 59), utc(6, 22, 0)]
    decisions = [check(demo_account(), order(), at, rules) for at in times]
    assert [d.accepted for d in decisions] == [True, False, False, True]
    message = "trading window is closed from Friday 21:00 to Sunday 23:00 Europe/Prague"
    for rejected in (decisions[1], decisions[2]):
        assert reasons(rejected) == [("OUTSIDE_TRADING_WINDOW", message)]


# REQ-RULES-007: order of reasons


@pytest.mark.req("REQ-RULES-007")
def test_three_broken_rules() -> None:
    decision = check(
        demo_account(),
        order(instrument="BTCUSD", lots="1", stop_loss_pips=None),
        SATURDAY,
        default_rules(),
    )
    assert codes(decision) == [
        "STOP_LOSS_REQUIRED",
        "INSTRUMENT_NOT_ALLOWED",
        "OUTSIDE_TRADING_WINDOW",
    ]


@pytest.mark.req("REQ-RULES-007")
def test_daily_loss_and_risk() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    decision = check(account, order(lots="5", stop_loss_pips="30"), WEDNESDAY, default_rules())
    assert codes(decision) == ["DAILY_LOSS_LIMIT_REACHED", "RISK_PER_TRADE_EXCEEDED"]


@pytest.mark.req("REQ-RULES-007")
def test_window_daily_loss_and_risk() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    decision = check(account, order(lots="5", stop_loss_pips="30"), SATURDAY, default_rules())
    assert codes(decision) == [
        "OUTSIDE_TRADING_WINDOW",
        "DAILY_LOSS_LIMIT_REACHED",
        "RISK_PER_TRADE_EXCEEDED",
    ]


@pytest.mark.req("REQ-RULES-007")
def test_four_broken_rules() -> None:
    account = demo_account(realized_loss_today=Decimal("5000.00"))
    decision = check(
        account,
        order(instrument="BTCUSD", lots="1", stop_loss_pips=None),
        SATURDAY,
        default_rules(),
    )
    assert codes(decision) == [
        "STOP_LOSS_REQUIRED",
        "INSTRUMENT_NOT_ALLOWED",
        "OUTSIDE_TRADING_WINDOW",
        "DAILY_LOSS_LIMIT_REACHED",
    ]
