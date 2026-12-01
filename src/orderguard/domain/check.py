"""The pure check function."""

from __future__ import annotations

from datetime import datetime

from orderguard.domain import rules
from orderguard.domain.model import Account, Decision, Order, Reason
from orderguard.domain.rules_config import RuleConfig


def check(account: Account, order: Order, at: datetime, rules_config: RuleConfig) -> Decision:
    """Apply the rules in the fixed order of REQ-RULES-007 and build the decision."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("request time must carry time zone information")
    # Rules are evaluated in the order of REQ-RULES-007. F002 and F003 add the others
    # (trading window, daily loss limit, risk per trade) at their place in this order.
    found = (
        rules.stop_loss_required(order),
        rules.instrument_allowed(order, rules_config),
        rules.trading_window(at, rules_config),
        rules.daily_loss_limit(account, rules_config),
        rules.risk_per_trade(account, order, rules_config),
    )
    reasons = tuple(reason for reason in found if isinstance(reason, Reason))
    return Decision(accepted=not reasons, reasons=reasons)
