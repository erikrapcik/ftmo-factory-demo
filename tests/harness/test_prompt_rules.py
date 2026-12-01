"""Harness 1.4.0: rules in the coding prompt and the reviewer checklist."""

from __future__ import annotations

from conftest import ROOT

CODING = (ROOT / "harness/prompts/coding.md").read_text(encoding="utf-8")
REVIEWER = (ROOT / ".claude/agents/reviewer.md").read_text(encoding="utf-8")
PLANNER = (ROOT / "harness/prompts/planner.md").read_text(encoding="utf-8")


def test_coding_prompt_forbids_asserting_absence_of_later_features() -> None:
    assert "never assert that something a later feature will add does not exist yet" in CODING


def test_reviewer_checks_negative_tests_about_the_future() -> None:
    assert "**No negative tests about the future**" in REVIEWER
    assert "Report each one as `major`" in REVIEWER


def test_coding_prompt_explains_the_new_verify_steps() -> None:
    assert "diff size cap, the secret and security scans" in CODING
    assert "propose" in CODING and "split it" in CODING


def test_reviewer_checks_nosec_reasons() -> None:
    assert "every `# nosec` has a test ID and a reason" in REVIEWER


def test_planner_runs_subagents_in_the_foreground() -> None:
    assert "in the foreground" in PLANNER
