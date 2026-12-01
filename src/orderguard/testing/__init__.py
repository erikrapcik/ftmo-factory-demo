"""Public test-facing helpers (fakes, scripted collaborators, fixed clocks).

Acceptance tests import only this package and the public interfaces declared in specs/.
Nothing else in src/orderguard imports this package (INV-007).
"""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Any

from orderguard.domain import Account, RuleConfig, TradingWindow, WeeklyTime

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _weekly(text: str) -> WeeklyTime:
    name, clock = text.split(" ")
    hour, minute = clock.split(":")
    return WeeklyTime(_WEEKDAYS.index(name), time(int(hour), int(minute)))


class FixedClock:
    """A clock whose current time is always `at` (a timezone-aware datetime)."""

    def __init__(self, at: datetime) -> None:
        self._at = at

    def now(self) -> datetime:
        return self._at


def demo_account(**overrides: Any) -> Account:
    """Synthetic account demo-01; keyword arguments replace `Account` fields."""
    values: dict[str, Any] = {
        "id": "demo-01",
        "currency": "USD",
        "equity": Decimal("100000.00"),
        "start_of_day_equity": Decimal("100000.00"),
        "realized_loss_today": Decimal("1200.00"),
    }
    values.update(overrides)
    return Account(**values)


def default_rules(**overrides: Any) -> RuleConfig:
    """The default rule configuration (identical in value to config/orderguard.toml)."""
    values: dict[str, Any] = {
        "max_risk_per_order_percent": Decimal("1"),
        "daily_loss_limit_percent": Decimal("5"),
        "instruments": {
            "EURUSD": Decimal("10.00"),
            "GBPUSD": Decimal("10.00"),
            "USDJPY": Decimal("6.50"),
        },
        "closed_from": "friday 21:00",
        "closed_until": "sunday 23:00",
        "timezone": "UTC",
    }
    values.update(overrides)
    return RuleConfig(
        max_risk_per_order_percent=values["max_risk_per_order_percent"],
        daily_loss_limit_percent=values["daily_loss_limit_percent"],
        instruments=values["instruments"],
        trading_window=TradingWindow(
            closed_from=_weekly(values["closed_from"]),
            closed_until=_weekly(values["closed_until"]),
            timezone=values["timezone"],
        ),
    )
