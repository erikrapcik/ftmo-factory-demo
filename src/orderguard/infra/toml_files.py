"""TOML readers for the account file and the rule configuration file."""

from __future__ import annotations

import tomllib
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from orderguard.domain import (
    Account,
    InvalidInput,
    RuleConfig,
    TradingWindow,
    WeeklyTime,
)

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _load(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle, parse_float=Decimal)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise InvalidInput(f"cannot read {path}: {error}") from error


def _number(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise InvalidInput(f"not a number: {value!r}")
    return Decimal(value)


def _weekly(text: object) -> WeeklyTime:
    try:
        name, clock = str(text).split(" ")
        hour, minute = clock.split(":")
        return WeeklyTime(_WEEKDAYS.index(name), time(int(hour), int(minute)))
    except ValueError as error:
        raise InvalidInput(f"invalid weekly time: {text!r}") from error


class TomlAccountSource:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Account:
        data = _load(self._path)
        try:
            return Account(
                id=str(data["id"]),
                currency=str(data["currency"]),
                equity=_number(data["equity"]),
                start_of_day_equity=_number(data["start_of_day_equity"]),
                realized_loss_today=_number(data["realized_loss_today"]),
            )
        except KeyError as error:
            raise InvalidInput(f"missing key {error} in {self._path}") from error


class TomlRuleSource:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> RuleConfig:
        data = _load(self._path)
        try:
            limits = data["limits"]
            window = data["trading_window"]
            return RuleConfig(
                max_risk_per_order_percent=_number(limits["max_risk_per_order_percent"]),
                daily_loss_limit_percent=_number(limits["daily_loss_limit_percent"]),
                instruments={name: _number(v) for name, v in data["instruments"].items()},
                trading_window=TradingWindow(
                    closed_from=_weekly(window["closed_from"]),
                    closed_until=_weekly(window["closed_until"]),
                    timezone=str(window["timezone"]),
                ),
            )
        except KeyError as error:
            raise InvalidInput(f"missing key {error} in {self._path}") from error
