"""Feature tests for F006: invalid command line input exits with code 2."""

from __future__ import annotations

from pathlib import Path

import pytest

from orderguard.app.cli import main

DEMO_01 = (
    Path(__file__).resolve().parents[1]
    / "acceptance"
    / "cli"
    / "fixtures"
    / "accounts"
    / "demo-01.toml"
)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _argv(*extra: str, lots: str = "2") -> list[str]:
    return [
        "check",
        "--account",
        str(DEMO_01),
        "--instrument",
        "EURUSD",
        "--side",
        "buy",
        "--lots",
        lots,
        *extra,
    ]


@pytest.fixture(autouse=True)
def _cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


@pytest.mark.feature("F006")
@pytest.mark.parametrize(
    "argv",
    [
        _argv(lots="-Infinity"),
        _argv(lots="0.0"),
        _argv("--stop-loss-pips", "Infinity"),
        _argv("--stop-loss-pips", "-0.5"),
        _argv("--at", "2026-12-02"),
        _argv("--at", "2026-12-02T10:00:00"),
        _argv("--json", lots="NaN"),
        ["check", "--bogus"],
    ],
)
def test_invalid_input_exits_2(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err


@pytest.mark.feature("F006")
def test_zero_stop_loss_is_valid(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(_argv("--stop-loss-pips", "0", "--at", "2026-12-02T10:00:00Z"))
    captured = capsys.readouterr()
    assert code == 1
    assert "STOP_LOSS_REQUIRED" in captured.out
