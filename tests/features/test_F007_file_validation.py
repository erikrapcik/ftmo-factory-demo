"""Feature tests for F007: validation of the account file and the rule file."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from orderguard.domain import InvalidInput
from orderguard.infra.toml_files import TomlAccountSource, TomlRuleSource

pytestmark = pytest.mark.feature("F007")

ACCOUNT = """id = "a"
currency = "USD"
equity = 10
start_of_day_equity = 10
realized_loss_today = 0
"""

RULES = """[limits]
max_risk_per_order_percent = 1
daily_loss_limit_percent = 5

[instruments]
EURUSD = 10.00

[trading_window]
closed_from = "friday 21:00"
closed_until = "sunday 23:00"
timezone = "UTC"
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "f.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_account_is_accepted(tmp_path: Path) -> None:
    account = TomlAccountSource(_write(tmp_path, ACCOUNT)).load()
    assert account.equity == Decimal(10)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("equity = 10", "equity = true"),
        ("realized_loss_today = 0", "realized_loss_today = 0\nextra = 1"),
        ('currency = "USD"', 'currency = "usd"'),
        ("start_of_day_equity = 10", "start_of_day_equity = 0.0"),
        ('id = "a"', "id = 5"),
        ("equity = 10", "[equity]\nx = 1"),
    ],
)
def test_invalid_account_is_rejected(tmp_path: Path, old: str, new: str) -> None:
    with pytest.raises(InvalidInput):
        TomlAccountSource(_write(tmp_path, ACCOUNT.replace(old, new))).load()


def test_zero_equity_and_zero_loss_are_valid(tmp_path: Path) -> None:
    text = ACCOUNT.replace("equity = 10", "equity = 0", 1)
    assert TomlAccountSource(_write(tmp_path, text)).load().equity == 0


def test_valid_rules_are_accepted(tmp_path: Path) -> None:
    rules = TomlRuleSource(_write(tmp_path, RULES)).load()
    assert rules.instruments == {"EURUSD": Decimal("10.00")}


def test_empty_instruments_is_valid(tmp_path: Path) -> None:
    text = RULES.replace("EURUSD = 10.00\n", "")
    assert TomlRuleSource(_write(tmp_path, text)).load().instruments == {}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("EURUSD = 10.00", "EURUSD = 0"),
        ("EURUSD = 10.00", 'EURUSD = "10"'),
        ("daily_loss_limit_percent = 5", "daily_loss_limit_percent = -5"),
        ("[instruments]", "other = 1\n[instruments]"),
        ('"friday 21:00"', '"Friday 21:00"'),
        ('"friday 21:00"', '"friday 24:00"'),
        ('"friday 21:00"', '"friday 21:60"'),
        ('"friday 21:00"', '"funday 21:00"'),
        ('"sunday 23:00"', '"friday 21:00"'),
        ('"UTC"', '"Mars/Olympus_Mons"'),
        ('"UTC"', '"/etc/passwd"'),
        ('"UTC"', "5"),
        ('timezone = "UTC"', ""),
    ],
)
def test_invalid_rules_are_rejected(tmp_path: Path, old: str, new: str) -> None:
    with pytest.raises(InvalidInput):
        TomlRuleSource(_write(tmp_path, RULES.replace(old, new))).load()


def test_missing_table_is_rejected(tmp_path: Path) -> None:
    text = RULES.split("[instruments]")[0]
    with pytest.raises(InvalidInput):
        TomlRuleSource(_write(tmp_path, text)).load()
