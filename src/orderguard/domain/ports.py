"""Ports: what the use cases need from the outside world."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from orderguard.domain.model import Account
from orderguard.domain.rules_config import RuleConfig


class InvalidInput(Exception):
    """Raised by adapters when an input file or value is invalid."""


class Clock(Protocol):
    def now(self) -> datetime: ...


class AccountSource(Protocol):
    def load(self) -> Account: ...


class RuleSource(Protocol):
    def load(self) -> RuleConfig: ...
