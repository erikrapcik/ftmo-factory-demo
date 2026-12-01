"""Feature tests of F005: JSON output and version of the CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orderguard.app.cli import main

REPO_ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = REPO_ROOT / "tests" / "acceptance" / "cli" / "fixtures" / "accounts" / "demo-01.toml"


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)


def _argv(*extra: str, stop_loss: bool = True) -> list[str]:
    argv = [
        "check",
        "--account",
        str(ACCOUNT),
        "--instrument",
        "EURUSD",
        "--side",
        "buy",
        "--lots",
        "2",
        "--at",
        "2026-12-02T10:00:00Z",
    ]
    if stop_loss:
        argv += ["--stop-loss-pips", "30"]
    return [*argv, *extra]


@pytest.mark.feature("F005")
def test_json_reject_without_stop_loss(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(_argv("--json", stop_loss=False))
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    data = json.loads(out)
    assert list(data) == ["decision", "reasons"]
    assert data["decision"] == "REJECT"
    assert data["reasons"][0]["code"] == "STOP_LOSS_REQUIRED"
    assert code == 1


@pytest.mark.feature("F005")
def test_json_exit_code_matches_text(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_argv("--json")) == main(_argv()) == 0
    capsys.readouterr()


@pytest.mark.feature("F005")
def test_version_is_printed_without_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("orderguard ")
    assert out.endswith("\n")
