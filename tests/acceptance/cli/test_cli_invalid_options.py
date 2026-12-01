# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area CLI: invalid command line input (feature F006).

The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from orderguard.app.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_01 = Path(__file__).resolve().parent / "fixtures" / "accounts" / "demo-01.toml"


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


def check_args(**options: str | None) -> list[str]:
    """The accepted order; an option set to a string replaces its value, None removes it."""
    values: dict[str, str | None] = {
        "--account": str(DEMO_01),
        "--instrument": "EURUSD",
        "--side": "buy",
        "--lots": "2",
        "--stop-loss-pips": "30",
        "--at": "2026-12-02T10:00:00Z",
    }
    for name, value in options.items():
        values["--" + name.replace("_", "-")] = value
    argv = ["check"]
    for name, value in values.items():
        if value is not None:
            argv += [name, value]
    return argv


def assert_invalid(capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    code = main(argv)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert code == 2


@pytest.mark.req("REQ-CLI-005")
def test_no_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, [])


@pytest.mark.req("REQ-CLI-005")
def test_unknown_option(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, [*check_args(), "--colour", "red"])


@pytest.mark.req("REQ-CLI-005")
def test_missing_instrument(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(instrument=None))


@pytest.mark.req("REQ-CLI-005")
def test_side_not_buy_or_sell(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(side="hold"))


@pytest.mark.req("REQ-CLI-005")
def test_zero_lots(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(lots="0"))


@pytest.mark.req("REQ-CLI-005")
def test_negative_lots(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(lots="-1"))


@pytest.mark.req("REQ-CLI-005")
def test_lots_not_a_number(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(lots="abc"))
    assert_invalid(capsys, check_args(lots="NaN"))
    assert_invalid(capsys, check_args(lots="Infinity"))


@pytest.mark.req("REQ-CLI-005")
def test_negative_stop_loss(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(stop_loss_pips="-5"))


@pytest.mark.req("REQ-CLI-005")
def test_stop_loss_not_a_number(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(stop_loss_pips="ten"))
    assert_invalid(capsys, check_args(stop_loss_pips="NaN"))


@pytest.mark.req("REQ-CLI-005")
def test_malformed_time(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(at="yesterday"))


@pytest.mark.req("REQ-CLI-005")
def test_time_without_offset(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, check_args(at="2026-12-02T10:00:00"))


@pytest.mark.req("REQ-CLI-005")
def test_invalid_input_with_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert_invalid(capsys, [*check_args(lots="-1"), "--json"])
