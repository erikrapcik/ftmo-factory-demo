"""TOML readers for the account file and the rule configuration file."""

from __future__ import annotations

import re
import tomllib
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from orderguard.domain import (
    Account,
    InvalidInput,
    RuleConfig,
    TradingWindow,
    WeeklyTime,
)

_ACCOUNT_KEYS = (
    "id",
    "currency",
    "equity",
    "start_of_day_equity",
    "realized_loss_today",
)
_LIMIT_KEYS = ("max_risk_per_order_percent", "daily_loss_limit_percent")
_WINDOW_KEYS = ("closed_from", "closed_until", "timezone")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _load(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle, parse_float=Decimal)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise InvalidInput(f"cannot read {path}: {error}") from error


_WEEKLY = re.compile(r"([a-z]+) ([01][0-9]|2[0-3]):([0-5][0-9])")


def _number(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise InvalidInput(f"{name} is not a number: {value!r}")
    return Decimal(value)


def _positive(value: object, name: str) -> Decimal:
    number = _number(value, name)
    if not number > 0:
        raise InvalidInput(f"{name} must be more than zero")
    return number


def _table(data: dict[str, Any], name: str, keys: tuple[str, ...] | None) -> dict[str, Any]:
    value = data[name]
    if not isinstance(value, dict):
        raise InvalidInput(f"{name} must be a table")
    table = cast("dict[str, Any]", value)
    if keys is not None:
        _exact_keys(table, keys, name)
    return table


def _exact_keys(table: dict[str, Any], keys: tuple[str, ...], where: str) -> None:
    for key in keys:
        if key not in table:
            raise InvalidInput(f"missing key {key} in {where}")
    for key in table:
        if key not in keys:
            raise InvalidInput(f"unknown key {key} in {where}")


def _weekly(text: object, name: str) -> WeeklyTime:
    match = _WEEKLY.fullmatch(text) if isinstance(text, str) else None
    if match is None or match.group(1) not in _WEEKDAYS:
        raise InvalidInput(f"{name} is not a weekly time like 'friday 21:00': {text!r}")
    return WeeklyTime(
        _WEEKDAYS.index(match.group(1)), time(int(match.group(2)), int(match.group(3)))
    )


def _timezone(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise InvalidInput(f"timezone must be a time zone name: {value!r}")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise InvalidInput(f"unknown time zone: {value!r}") from error
    return value


class TomlAccountSource:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Account:
        data = _load(self._path)
        try:
            _exact_keys(data, _ACCOUNT_KEYS, "account file")
            account_id = data["id"]
            if not isinstance(account_id, str) or not account_id:
                raise InvalidInput("id must be a non-empty string")
            if data["currency"] != "USD":
                raise InvalidInput("currency must be USD")
            equity = _number(data["equity"], "equity")
            if equity < 0:
                raise InvalidInput("equity must not be negative")
            start = _positive(data["start_of_day_equity"], "start_of_day_equity")
            loss = _number(data["realized_loss_today"], "realized_loss_today")
            if loss < 0:
                raise InvalidInput("realized_loss_today must not be negative")
            return Account(
                id=account_id,
                currency="USD",
                equity=equity,
                start_of_day_equity=start,
                realized_loss_today=loss,
            )
        except InvalidInput as error:
            raise InvalidInput(f"{self._path}: {error}") from error


class TomlRuleSource:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> RuleConfig:
        data = _load(self._path)
        try:
            _exact_keys(data, ("limits", "instruments", "trading_window"), "rule file")
            limits = _table(data, "limits", _LIMIT_KEYS)
            instruments = _table(data, "instruments", None)
            window = _table(data, "trading_window", _WINDOW_KEYS)
            closed_from = _weekly(window["closed_from"], "closed_from")
            closed_until = _weekly(window["closed_until"], "closed_until")
            if closed_from == closed_until:
                raise InvalidInput("closed_from and closed_until must differ")
            return RuleConfig(
                max_risk_per_order_percent=_positive(
                    limits["max_risk_per_order_percent"], "max_risk_per_order_percent"
                ),
                daily_loss_limit_percent=_positive(
                    limits["daily_loss_limit_percent"], "daily_loss_limit_percent"
                ),
                instruments={name: _positive(v, name) for name, v in instruments.items()},
                trading_window=TradingWindow(
                    closed_from=closed_from,
                    closed_until=closed_until,
                    timezone=_timezone(window["timezone"]),
                ),
            )
        except InvalidInput as error:
            raise InvalidInput(f"{self._path}: {error}") from error
