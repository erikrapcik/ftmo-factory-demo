# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area RULES: decision, stop loss, instruments, request time (feature F001).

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


@pytest.mark.req("REQ-RULES-001")
def test_order_within_all_limits() -> None:
    decision = check(demo_account(), order(), WEDNESDAY, default_rules())
    assert decision.accepted is True
    assert decision.reasons == ()


@pytest.mark.req("REQ-RULES-001")
def test_sell_order_within_all_limits() -> None:
    decision = check(
        demo_account(),
        order(instrument="USDJPY", lots="2", stop_loss_pips="40", side="sell"),
        WEDNESDAY,
        default_rules(),
    )
    assert decision.accepted is True
    assert decision.reasons == ()


@pytest.mark.req("REQ-RULES-001")
def test_rejection_carries_code_and_message() -> None:
    decision = check(demo_account(), order(stop_loss_pips=None), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [("STOP_LOSS_REQUIRED", "stop loss is required")]


@pytest.mark.req("REQ-RULES-002")
def test_stop_loss_of_30_pips() -> None:
    decision = check(demo_account(), order(stop_loss_pips="30"), WEDNESDAY, default_rules())
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-002")
def test_no_stop_loss() -> None:
    decision = check(demo_account(), order(stop_loss_pips=None), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert codes(decision) == ["STOP_LOSS_REQUIRED"]


@pytest.mark.req("REQ-RULES-002")
def test_zero_stop_loss() -> None:
    decision = check(demo_account(), order(stop_loss_pips="0"), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [("STOP_LOSS_REQUIRED", "stop loss is required")]


@pytest.mark.req("REQ-RULES-003")
def test_allowed_instrument() -> None:
    decision = check(
        demo_account(),
        order(instrument="GBPUSD", lots="1", stop_loss_pips="25"),
        WEDNESDAY,
        default_rules(),
    )
    assert decision.accepted is True


@pytest.mark.req("REQ-RULES-003")
def test_instrument_not_configured() -> None:
    decision = check(
        demo_account(),
        order(instrument="BTCUSD", lots="1", stop_loss_pips="25"),
        WEDNESDAY,
        default_rules(),
    )
    assert decision.accepted is False
    assert reasons(decision) == [("INSTRUMENT_NOT_ALLOWED", "instrument BTCUSD is not allowed")]


@pytest.mark.req("REQ-RULES-003")
def test_instrument_in_lower_case() -> None:
    decision = check(demo_account(), order(instrument="eurusd"), WEDNESDAY, default_rules())
    assert decision.accepted is False
    assert reasons(decision) == [("INSTRUMENT_NOT_ALLOWED", "instrument eurusd is not allowed")]


@pytest.mark.req("REQ-RULES-010")
def test_naive_request_time() -> None:
    naive = datetime(2026, 12, 2, 10, 0)  # no tzinfo: the scenario needs a naive time
    with pytest.raises(ValueError):
        check(demo_account(), order(), naive, default_rules())
