# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area CLI: invalid account file and rule configuration (feature F007).

The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from orderguard.app.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_01 = Path(__file__).resolve().parent / "fixtures" / "accounts" / "demo-01.toml"
ACCOUNT = DEMO_01.read_text(encoding="utf-8")
CONFIG = (REPO_ROOT / "config" / "orderguard.toml").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


def check_args(account: Path = DEMO_01, config: Path | None = None) -> list[str]:
    argv = ["check", "--account", str(account), "--instrument", "EURUSD", "--side", "buy"]
    argv += ["--lots", "2", "--stop-loss-pips", "30", "--at", "2026-12-02T10:00:00Z"]
    if config is not None:
        argv += ["--config", str(config)]
    return argv


def assert_invalid(capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    code = main(argv)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert code == 2


def edited(text: str, old: str, new: str) -> str:
    assert old in text, f"{old!r} not found"
    return text.replace(old, new)


def account_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "account.toml"
    path.write_text(text, encoding="utf-8")
    return path


def config_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "orderguard.toml"
    path.write_text(text, encoding="utf-8")
    return path


# REQ-CLI-008: invalid account file


@pytest.mark.req("REQ-CLI-008")
def test_missing_account_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert_invalid(capsys, check_args(account=tmp_path / "missing.toml"))


@pytest.mark.req("REQ-CLI-008")
def test_account_file_not_toml(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    account = account_file(tmp_path, "this is not toml = = =\n")
    assert_invalid(capsys, check_args(account=account))


@pytest.mark.req("REQ-CLI-008")
def test_account_field_missing(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    account = account_file(tmp_path, edited(ACCOUNT, "realized_loss_today = 1200.00\n", ""))
    assert_invalid(capsys, check_args(account=account))


@pytest.mark.req("REQ-CLI-008")
def test_unknown_account_field(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    account = account_file(tmp_path, ACCOUNT + "leverage = 30\n")
    assert_invalid(capsys, check_args(account=account))


@pytest.mark.req("REQ-CLI-008")
def test_amount_not_a_number(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, "\nequity = 100000.00\n", '\nequity = "100000.00"\n')
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-008")
def test_currency_not_usd(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, 'currency = "USD"', 'currency = "EUR"')
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-008")
def test_negative_equity(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, "\nequity = 100000.00\n", "\nequity = -1.00\n")
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-008")
def test_zero_start_of_day_equity(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, "start_of_day_equity = 100000.00", "start_of_day_equity = 0")
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-008")
def test_negative_realized_loss(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, "realized_loss_today = 1200.00", "realized_loss_today = -10.00")
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-008")
def test_empty_account_id(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(ACCOUNT, 'id = "demo-01"', 'id = ""')
    assert_invalid(capsys, check_args(account=account_file(tmp_path, text)))


# REQ-CLI-009: invalid rule configuration


@pytest.mark.req("REQ-CLI-009")
def test_missing_configuration_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert_invalid(capsys, check_args(config=tmp_path / "missing.toml"))


@pytest.mark.req("REQ-CLI-009")
def test_no_configuration_at_the_default_location(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert_invalid(capsys, check_args())


@pytest.mark.req("REQ-CLI-009")
def test_configuration_not_toml(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert_invalid(capsys, check_args(config=config_file(tmp_path, "[limits\n")))


@pytest.mark.req("REQ-CLI-009")
def test_configuration_key_missing(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, "daily_loss_limit_percent = 5\n", "")
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_unknown_configuration_key(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(
        CONFIG, "daily_loss_limit_percent = 5\n", "daily_loss_limit_percent = 5\nmax_lots = 10\n"
    )
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_percentage_not_more_than_zero(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, "max_risk_per_order_percent = 1\n", "max_risk_per_order_percent = 0\n")
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_negative_pip_value(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, "USDJPY = 6.50\n", "USDJPY = -6.50\n")
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_malformed_weekly_time(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, 'closed_from = "friday 21:00"', 'closed_from = "fri 21:00"')
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_unknown_time_zone(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, 'timezone = "UTC"', 'timezone = "Mars/Olympus_Mons"')
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))


@pytest.mark.req("REQ-CLI-009")
def test_empty_instruments_table_is_valid(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    text = edited(CONFIG, "EURUSD = 10.00\nGBPUSD = 10.00\nUSDJPY = 6.50\n", "")
    code = main(check_args(config=config_file(tmp_path, text)))
    captured = capsys.readouterr()
    assert captured.out == "REJECT\n  INSTRUMENT_NOT_ALLOWED  instrument EURUSD is not allowed\n"
    assert code == 1


@pytest.mark.req("REQ-CLI-009")
def test_empty_closed_period(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    text = edited(CONFIG, 'closed_until = "sunday 23:00"', 'closed_until = "friday 21:00"')
    assert_invalid(capsys, check_args(config=config_file(tmp_path, text)))
