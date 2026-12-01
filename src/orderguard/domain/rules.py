"""One function per rule. Each returns a Reason when the rule is broken, else None."""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from orderguard.domain.model import Account, Order, Reason, ReasonCode
from orderguard.domain.money import display_amount
from orderguard.domain.rules_config import RuleConfig


def stop_loss_required(order: Order) -> Reason | None:
    if order.stop_loss_pips is None or order.stop_loss_pips == 0:
        return Reason(ReasonCode.STOP_LOSS_REQUIRED, "stop loss is required")
    return None


def instrument_allowed(order: Order, rules: RuleConfig) -> Reason | None:
    if order.instrument not in rules.instruments:
        return Reason(
            ReasonCode.INSTRUMENT_NOT_ALLOWED,
            f"instrument {order.instrument} is not allowed",
        )
    return None


_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _minutes_in_week(weekday: int, at: time) -> int:
    return (weekday * 24 + at.hour) * 60 + at.minute


def trading_window(at: datetime, rules: RuleConfig) -> Reason | None:
    window = rules.trading_window
    local = at.astimezone(ZoneInfo(window.timezone))
    now = _minutes_in_week(local.weekday(), local.time())
    start = _minutes_in_week(window.closed_from.weekday, window.closed_from.at)
    end = _minutes_in_week(window.closed_until.weekday, window.closed_until.at)
    closed = start <= now < end if start <= end else now >= start or now < end
    if not closed:
        return None
    first, last = window.closed_from, window.closed_until
    return Reason(
        ReasonCode.OUTSIDE_TRADING_WINDOW,
        f"trading window is closed from {_WEEKDAY_NAMES[first.weekday]} "
        f"{first.at:%H:%M} to {_WEEKDAY_NAMES[last.weekday]} {last.at:%H:%M} {window.timezone}",
    )


def daily_loss_limit(account: Account, rules: RuleConfig) -> Reason | None:
    limit = account.start_of_day_equity * rules.daily_loss_limit_percent / 100
    loss = account.realized_loss_today
    if loss >= limit:
        return Reason(
            ReasonCode.DAILY_LOSS_LIMIT_REACHED,
            f"realized loss today {display_amount(loss)} USD "
            f"reached daily limit {display_amount(limit)} USD",
        )
    return None


def risk_per_trade(account: Account, order: Order, rules: RuleConfig) -> Reason | None:
    pip_value = rules.instruments.get(order.instrument)
    if pip_value is None or order.stop_loss_pips is None or order.stop_loss_pips == 0:
        return None
    risk = order.lots * order.stop_loss_pips * pip_value
    limit = account.equity * rules.max_risk_per_order_percent / 100
    if risk > limit:
        return Reason(
            ReasonCode.RISK_PER_TRADE_EXCEEDED,
            f"risk {display_amount(risk)} USD exceeds limit {display_amount(limit)} USD",
        )
    return None
