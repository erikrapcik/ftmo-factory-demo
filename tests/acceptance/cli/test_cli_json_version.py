# pyright: reportMissingImports=false, reportAttributeAccessIssue=false
# isort: skip_file
"""Acceptance tests of area CLI: JSON output and version (feature F005).

The pyright comment above keeps the static checks of earlier features green while the
product modules these tests import do not exist yet (changes/0001-orderguard-v1/design.md).
"""

from __future__ import annotations

import json
from importlib.metadata import version
from pathlib import Path

import pytest

from orderguard.app.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
ACCOUNTS = Path(__file__).resolve().parent / "fixtures" / "accounts"
DEMO_01 = ACCOUNTS / "demo-01.toml"
DEMO_02 = ACCOUNTS / "demo-02.toml"
WEDNESDAY = "2026-12-02T10:00:00Z"


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


def check_args(account: Path = DEMO_01, lots: str = "2", stop_loss_pips: str = "30") -> list[str]:
    return [
        "check",
        "--account",
        str(account),
        "--instrument",
        "EURUSD",
        "--side",
        "buy",
        "--lots",
        lots,
        "--stop-loss-pips",
        stop_loss_pips,
        "--at",
        WEDNESDAY,
    ]


def run(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, str, str]:
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# REQ-CLI-002: JSON output


@pytest.mark.req("REQ-CLI-002")
def test_rejected_order_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, [*check_args(lots="5", stop_loss_pips="30"), "--json"])
    assert out == (
        '{"decision": "REJECT", "reasons": [{"code": "RISK_PER_TRADE_EXCEEDED", '
        '"message": "risk 1500.00 USD exceeds limit 1000.00 USD"}]}\n'
    )
    assert (code, err) == (1, "")


@pytest.mark.req("REQ-CLI-002")
def test_accepted_order_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, [*check_args(), "--json"])
    assert out == '{"decision": "ACCEPT", "reasons": []}\n'
    assert (code, err) == (0, "")


@pytest.mark.req("REQ-CLI-002")
def test_several_reasons_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    argv = [*check_args(account=DEMO_02, lots="5", stop_loss_pips="30"), "--json"]
    code, out, _ = run(capsys, argv)
    assert out.count("\n") == 1
    assert json.loads(out) == {
        "decision": "REJECT",
        "reasons": [
            {
                "code": "DAILY_LOSS_LIMIT_REACHED",
                "message": "realized loss today 5000.00 USD reached daily limit 5000.00 USD",
            },
            {
                "code": "RISK_PER_TRADE_EXCEEDED",
                "message": "risk 1500.00 USD exceeds limit 1000.00 USD",
            },
        ],
    }
    assert code == 1


# REQ-CLI-006: version


@pytest.mark.req("REQ-CLI-006")
def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, ["--version"])
    assert out == f"orderguard {version('orderguard')}\n"
    assert code == 0
