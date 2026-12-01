"""Data types of the rule check: account, order, reasons and decision."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class ReasonCode(StrEnum):
    STOP_LOSS_REQUIRED = "STOP_LOSS_REQUIRED"
    INSTRUMENT_NOT_ALLOWED = "INSTRUMENT_NOT_ALLOWED"
    OUTSIDE_TRADING_WINDOW = "OUTSIDE_TRADING_WINDOW"
    DAILY_LOSS_LIMIT_REACHED = "DAILY_LOSS_LIMIT_REACHED"
    RISK_PER_TRADE_EXCEEDED = "RISK_PER_TRADE_EXCEEDED"


@dataclass(frozen=True)
class Account:
    id: str
    currency: str
    equity: Decimal
    start_of_day_equity: Decimal
    realized_loss_today: Decimal


@dataclass(frozen=True)
class Order:
    instrument: str
    side: Side
    lots: Decimal
    stop_loss_pips: Decimal | None


@dataclass(frozen=True)
class Reason:
    code: ReasonCode
    message: str


@dataclass(frozen=True)
class Decision:
    accepted: bool
    reasons: tuple[Reason, ...]
