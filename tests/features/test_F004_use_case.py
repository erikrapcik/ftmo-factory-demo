"""F004: use case, file readers and clock."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from orderguard.domain import Order, Side
from orderguard.infra.clock import SystemClock
from orderguard.infra.toml_files import TomlAccountSource, TomlRuleSource
from orderguard.testing import FixedClock, default_rules, demo_account
from orderguard.usecases import check_order

pytestmark = pytest.mark.feature("F004")

ORDER = Order("EURUSD", Side.BUY, Decimal("5"), Decimal("30"))
WEDNESDAY = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


class _Accounts:
    def load(self):  # type: ignore[no-untyped-def]
        return demo_account()


class _Rules:
    def load(self):  # type: ignore[no-untyped-def]
        return default_rules()


def test_use_case_uses_at_over_clock() -> None:
    decision = check_order(ORDER, _Accounts(), _Rules(), FixedClock(SATURDAY), WEDNESDAY)
    assert [r.code.value for r in decision.reasons] == ["RISK_PER_TRADE_EXCEEDED"]


def test_use_case_uses_clock_without_at() -> None:
    decision = check_order(ORDER, _Accounts(), _Rules(), FixedClock(SATURDAY))
    assert "OUTSIDE_TRADING_WINDOW" in [r.code.value for r in decision.reasons]


def test_system_clock_is_aware_utc() -> None:
    assert SystemClock().now().utcoffset() == WEDNESDAY.utcoffset()


def test_account_reader_is_exact_for_floats_and_integers(tmp_path: Path) -> None:
    path = tmp_path / "a.toml"
    path.write_text(
        'id = "x"\ncurrency = "USD"\nequity = 100000\n'
        "start_of_day_equity = 6.00\nrealized_loss_today = 0.3\n",
        encoding="utf-8",
    )
    account = TomlAccountSource(path).load()
    assert account.equity == Decimal("100000")
    assert account.realized_loss_today == Decimal("0.3")


def test_rule_reader_reads_shipped_config() -> None:
    config = TomlRuleSource(Path("config/orderguard.toml")).load()
    assert config.instruments["USDJPY"] == Decimal("6.50")
    assert config.trading_window.timezone == "UTC"
