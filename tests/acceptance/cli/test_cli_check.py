# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area CLI: text output, account file, request time, configuration (F004).

Tests call `main(argv)` in process with the current working directory set to the repository
root, so the shipped `config/orderguard.toml` is the default configuration, as in the brief.
The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from orderguard.app.cli import main
from orderguard.testing import FixedClock

REPO_ROOT = Path(__file__).resolve().parents[3]
ACCOUNTS = Path(__file__).resolve().parent / "fixtures" / "accounts"
DEMO_01 = ACCOUNTS / "demo-01.toml"
DEMO_02 = ACCOUNTS / "demo-02.toml"
WEDNESDAY = "2026-12-02T10:00:00Z"
DEFAULT_CONFIG = (REPO_ROOT / "config" / "orderguard.toml").read_text(encoding="utf-8")
RISK_2_PERCENT_CONFIG = DEFAULT_CONFIG.replace(
    "max_risk_per_order_percent = 1\n", "max_risk_per_order_percent = 2\n"
)


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


def check_args(
    account: Path = DEMO_01,
    instrument: str = "EURUSD",
    side: str = "buy",
    lots: str = "2",
    stop_loss_pips: str | None = "30",
    at: str | None = WEDNESDAY,
) -> list[str]:
    argv = ["check", "--account", str(account), "--instrument", instrument]
    argv += ["--side", side, "--lots", lots]
    if stop_loss_pips is not None:
        argv += ["--stop-loss-pips", stop_loss_pips]
    if at is not None:
        argv += ["--at", at]
    return argv


def run(
    capsys: pytest.CaptureFixture[str], argv: list[str], clock: FixedClock | None = None
) -> tuple[int, str, str]:
    code = main(argv) if clock is None else main(argv, clock=clock)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def write_account(
    path: Path, equity: str, start_of_day_equity: str, realized_loss_today: str
) -> Path:
    path.write_text(
        'id = "test-account"\n'
        'currency = "USD"\n'
        f"equity = {equity}\n"
        f"start_of_day_equity = {start_of_day_equity}\n"
        f"realized_loss_today = {realized_loss_today}\n",
        encoding="utf-8",
    )
    return path


# REQ-CLI-001: text output and exit code


@pytest.mark.req("REQ-CLI-001")
def test_accepted_order(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, check_args())
    assert (code, out, err) == (0, "ACCEPT\n", "")


@pytest.mark.req("REQ-CLI-001")
def test_rejected_order(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, check_args(lots="5", stop_loss_pips="30"))
    assert out == "REJECT\n  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD\n"
    assert (code, err) == (1, "")


@pytest.mark.req("REQ-CLI-001")
def test_several_reasons(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, check_args(account=DEMO_02, lots="5", stop_loss_pips="30"))
    assert out == (
        "REJECT\n"
        "  DAILY_LOSS_LIMIT_REACHED  realized loss today 5000.00 USD reached daily limit 5000.00 USD\n"
        "  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD\n"
    )
    assert (code, err) == (1, "")


# REQ-CLI-003: account file


@pytest.mark.req("REQ-CLI-003")
def test_account_values_come_from_the_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    account = write_account(tmp_path / "account.toml", "50000.00", "100000.00", "0")
    code, out, _ = run(capsys, check_args(account=account))
    assert out == "REJECT\n  RISK_PER_TRADE_EXCEEDED  risk 600.00 USD exceeds limit 500.00 USD\n"
    assert code == 1


@pytest.mark.req("REQ-CLI-003")
def test_integer_amounts(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    account = write_account(tmp_path / "account.toml", "100000", "100000", "0")
    code, out, _ = run(capsys, check_args(account=account, lots="5", stop_loss_pips="20"))
    assert (code, out) == (0, "ACCEPT\n")


@pytest.mark.req("REQ-CLI-003")
def test_decimal_amounts_are_exact(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    account = write_account(tmp_path / "account.toml", "300.00", "300.00", "0.00")
    code, out, _ = run(capsys, check_args(account=account, lots="0.1", stop_loss_pips="3"))
    assert (code, out) == (0, "ACCEPT\n")


@pytest.mark.req("REQ-CLI-003")
def test_file_amounts_binary_floating_point_cannot_represent(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    account = write_account(tmp_path / "account.toml", "100000.00", "6.00", "0.3")
    code, out, _ = run(capsys, check_args(account=account))
    assert out == (
        "REJECT\n"
        "  DAILY_LOSS_LIMIT_REACHED  realized loss today 0.30 USD reached daily limit 0.30 USD\n"
    )
    assert code == 1


# REQ-CLI-004: request time


@pytest.mark.req("REQ-CLI-004")
def test_explicit_time_in_the_closed_period(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, check_args(at="2026-12-05T12:00:00Z"))
    assert out == (
        "REJECT\n"
        "  OUTSIDE_TRADING_WINDOW  trading window is closed from Friday 21:00 to Sunday 23:00 UTC\n"
    )
    assert code == 1


@pytest.mark.req("REQ-CLI-004")
def test_explicit_time_with_an_offset_inside_the_period(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys, check_args(at="2026-12-04T22:00:00+01:00"))
    lines = out.splitlines()
    assert lines[0] == "REJECT"
    assert [line.split()[0] for line in lines[1:]] == ["OUTSIDE_TRADING_WINDOW"]
    assert code == 1


@pytest.mark.req("REQ-CLI-004")
def test_explicit_time_with_an_offset_outside_the_period(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys, check_args(at="2026-12-04T21:59:00+01:00"))
    assert (code, out) == (0, "ACCEPT\n")


@pytest.mark.req("REQ-CLI-004")
def test_explicit_time_with_a_negative_offset(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, check_args(at="2026-12-04T16:00:00-05:00"))
    lines = out.splitlines()
    assert lines[0] == "REJECT"
    assert [line.split()[0] for line in lines[1:]] == ["OUTSIDE_TRADING_WINDOW"]
    assert code == 1


@pytest.mark.req("REQ-CLI-004")
def test_current_time_in_the_closed_period(capsys: pytest.CaptureFixture[str]) -> None:
    clock = FixedClock(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
    code, out, _ = run(capsys, check_args(at=None), clock=clock)
    lines = out.splitlines()
    assert lines[0] == "REJECT"
    assert [line.split()[0] for line in lines[1:]] == ["OUTSIDE_TRADING_WINDOW"]
    assert code == 1


@pytest.mark.req("REQ-CLI-004")
def test_current_time_on_a_weekday(capsys: pytest.CaptureFixture[str]) -> None:
    clock = FixedClock(datetime(2026, 12, 2, 10, 0, tzinfo=UTC))
    code, out, _ = run(capsys, check_args(at=None), clock=clock)
    assert (code, out) == (0, "ACCEPT\n")


# REQ-CLI-007: rule configuration file


@pytest.mark.req("REQ-CLI-007")
def test_default_configuration_location(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "orderguard.toml").write_text(RISK_2_PERCENT_CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    code, out, _ = run(capsys, check_args(lots="5", stop_loss_pips="30"))
    assert (code, out) == (0, "ACCEPT\n")


@pytest.mark.req("REQ-CLI-007")
def test_explicit_configuration_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    config = tmp_path / "risk-2.toml"
    config.write_text(RISK_2_PERCENT_CONFIG, encoding="utf-8")
    argv = [*check_args(lots="5", stop_loss_pips="30"), "--config", str(config)]
    code, out, _ = run(capsys, argv)
    assert (code, out) == (0, "ACCEPT\n")


@pytest.mark.req("REQ-CLI-007")
def test_shipped_configuration_holds_the_defaults(capsys: pytest.CaptureFixture[str]) -> None:
    cases = [
        (
            check_args(instrument="USDJPY", side="sell", lots="4", stop_loss_pips="40"),
            "  RISK_PER_TRADE_EXCEEDED  risk 1040.00 USD exceeds limit 1000.00 USD",
        ),
        (
            check_args(instrument="BTCUSD", lots="1", stop_loss_pips="25"),
            "  INSTRUMENT_NOT_ALLOWED  instrument BTCUSD is not allowed",
        ),
        (
            check_args(at="2026-12-04T21:00:00Z"),
            "  OUTSIDE_TRADING_WINDOW  trading window is closed from Friday 21:00 to Sunday 23:00 UTC",
        ),
    ]
    for argv, reason_line in cases:
        code, out, _ = run(capsys, argv)
        assert out == f"REJECT\n{reason_line}\n"
        assert code == 1
    gbpusd = check_args(instrument="GBPUSD", lots="10", stop_loss_pips="10")
    code, out, _ = run(capsys, gbpusd)
    assert (code, out) == (0, "ACCEPT\n")
