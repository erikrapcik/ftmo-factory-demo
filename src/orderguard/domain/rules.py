"""One function per rule. Each returns a Reason when the rule is broken, else None."""

from __future__ import annotations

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
