"""Harness 1.4.0: audit.py writes a Markdown audit report of a change."""

from __future__ import annotations

import json

from conftest import ToyRepo, run_script

REVIEW = """\
# Review of 0001-toy

## Gate 2 review

| Severity | File:line | Finding | Rule |
|---|---|---|---|
| minor | src/toy/__init__.py:1 | answer() lacks a docstring | conventions |
"""


def audited(toy: ToyRepo) -> ToyRepo:
    toy.git("switch", "-q", "main")
    toy.git(
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "harness: adopt template v1.4.0",
        "-m",
        "Harness-Lock: owner\nHarness-Template: v1.4.0",
    )
    toy.git("switch", "-q", "change/0001-toy")
    toy.git("rebase", "-q", "main")
    toy.git(
        "commit", "-q", "--allow-empty", "-m", "0001: gate 2 approved", "-m", "Harness-Lock: owner"
    )
    toy.write("changes/0001-toy/review.md", REVIEW)
    toy.lock()
    toy.commit("0001: review")
    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    toy.write(
        "harness/questions.md",
        toy.read("harness/questions.md")
        + "\n## Q-001: Should answer() accept a seed?\n- Status: open\n"
        "- Asked: 2026-11-30 by coding, feature F001, change 0001-toy\n- Question: unclear.\n",
    )
    toy.commit("F001: question Q-001")
    logs = toy.path / "harness/logs"
    logs.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "start": "2026-11-30T10:00:00+00:00",
            "role": "planner",
            "feature": None,
            "mode": "detail",
            "change": "0001-toy",
            "session_id": "sess-plan",
            "model": "opus",
            "turns": 41,
            "cost_usd": 1.25,
            "stop_reason": "success",
            "unfinished": False,
        },
        {
            "start": "2026-11-30T11:00:00+00:00",
            "role": "coding",
            "feature": "F001",
            "change": "0001-toy",
            "session_id": "sess-code",
            "model": "sonnet",
            "turns": 12,
            "cost_usd": 0.4,
            "verify": "passed",
        },
        {
            "start": "2026-11-30T12:00:00+00:00",
            "role": "coding",
            "feature": "F009",
            "change": "0002-other",
            "session_id": "sess-other",
            "model": "sonnet",
            "turns": 3,
            "cost_usd": 0.1,
            "verify": "failed",
        },
    ]
    (logs / "sessions.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )
    return toy


def test_audit_report_covers_gates_sessions_commits_verify_review_and_questions(
    toy: ToyRepo,
) -> None:
    repo = audited(toy)
    result = run_script(repo.path, "audit.py", "0001")
    assert result.returncode == 0, result.stderr
    report = result.stdout
    assert report.startswith("# Audit: change 0001-toy\n")
    # harness version the change was built with
    assert "| template adopted before the change | v1.4.0" in report
    # gates: when and by whom
    author = repo.git("log", "-1", "--format=%an", "--grep=^0001: gate 2 approved").strip()
    assert f"| gate 2 | 2026-11-27T10:00:00+00:00 | {author} |" in report
    # sessions: role, session id, model, turns, cost; other changes excluded
    assert "| planner | detail | sess-plan | opus | 41 | 1.25 | success |" in report
    assert "| coding | F001 | sess-code | sonnet | 12 | 0.40 | passed |" in report
    assert "sess-other" not in report
    assert "Total: 2 session(s), 53 turns, 1.65 USD" in report
    # commits with trailers
    assert "F001: verified" in report and "Harness-Role: coding, Harness-Feature: F001" in report
    # verify results
    assert "| F001 | passed |" in report
    # reviewer findings nested under the report heading
    assert "### Review of 0001-toy" in report and "answer() lacks a docstring" in report
    # open questions
    assert "1 open, 0 other." in report
    assert "### Q-001 (open): Should answer() accept a seed?" in report


def test_audit_without_local_logs_says_so(toy: ToyRepo) -> None:
    result = run_script(toy.path, "audit.py", "0001-toy")
    assert result.returncode == 0
    assert "No session log on this machine" in result.stdout


def test_audit_writes_a_file(toy: ToyRepo) -> None:
    target = toy.path.parent / "audit.md"
    result = run_script(toy.path, "audit.py", "0001", "--output", str(target))
    assert result.returncode == 0
    assert target.read_text(encoding="utf-8").startswith("# Audit: change 0001-toy")


def test_audit_unknown_change(toy: ToyRepo) -> None:
    result = run_script(toy.path, "audit.py", "0042")
    assert result.returncode == 2 and "unknown change" in result.stderr


def test_audit_has_no_long_dashes(toy: ToyRepo) -> None:
    report = run_script(audited(toy).path, "audit.py", "0001").stdout
    assert chr(0x2014) not in report and chr(0x2013) not in report


def test_audit_of_a_merged_change_finds_its_commits_by_name(toy: ToyRepo) -> None:
    repo = audited(toy)
    repo.git("switch", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "change/0001-toy")
    report = run_script(repo.path, "audit.py", "0001").stdout
    assert "Source: history of HEAD" in report
    assert "F001: verified" in report and "| template adopted before the change | v1.4.0" in report
    assert "harness: adopt template" not in report.split("## Commits")[1]
