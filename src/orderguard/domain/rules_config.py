"""The rule configuration."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import time
from decimal import Decimal


@dataclass(frozen=True)
class WeeklyTime:
    """A time in the weekly cycle. `weekday` is 0 (Monday) to 6 (Sunday)."""

    weekday: int
    at: time


@dataclass(frozen=True)
class TradingWindow:
    """One weekly closed period: closed_from inclusive, closed_until exclusive."""

    closed_from: WeeklyTime
    closed_until: WeeklyTime
    timezone: str


@dataclass(frozen=True)
class RuleConfig:
    max_risk_per_order_percent: Decimal
    daily_loss_limit_percent: Decimal
    instruments: Mapping[str, Decimal]
    trading_window: TradingWindow
