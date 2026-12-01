"""The check order use case."""

from __future__ import annotations

from datetime import datetime

from orderguard.domain import AccountSource, Clock, Decision, Order, RuleSource, check


def check_order(
    order: Order,
    accounts: AccountSource,
    rules: RuleSource,
    clock: Clock,
    at: datetime | None = None,
) -> Decision:
    """Load account and rules, take `at` or the clock's time, and run the domain check."""
    account = accounts.load()
    rule_config = rules.load()
    return check(account, order, at if at is not None else clock.now(), rule_config)
