"""Pure domain layer: types, rules, `check()` and ports (standard library only)."""

from orderguard.domain.check import check
from orderguard.domain.model import Account, Decision, Order, Reason, ReasonCode, Side
from orderguard.domain.money import display_amount
from orderguard.domain.ports import AccountSource, Clock, InvalidInput, RuleSource
from orderguard.domain.rules_config import RuleConfig, TradingWindow, WeeklyTime

__all__ = [
    "Account",
    "AccountSource",
    "Clock",
    "Decision",
    "InvalidInput",
    "Order",
    "Reason",
    "ReasonCode",
    "RuleConfig",
    "RuleSource",
    "Side",
    "TradingWindow",
    "WeeklyTime",
    "check",
    "display_amount",
]
