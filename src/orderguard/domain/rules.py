"""One function per rule. Each returns a Reason when the rule is broken, else None."""

from __future__ import annotations

from orderguard.domain.model import Order, Reason, ReasonCode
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
