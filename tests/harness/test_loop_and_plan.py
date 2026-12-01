"""H18: run_agent_loop.py with a fake claude; plan.py; refusal inside Claude Code; no literal IDs."""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import ROOT, ToyRepo, feature, run_script

TOOLS = ROOT / "tests/harness/fake_claude.py"


class Fake:
    def __init__(self, tmp: Path, plan: list[dict[str, Any]]) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        self.bin = tmp / "claude"
        self.bin.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{TOOLS}" "$@"\n', encoding="utf-8"
        )
        self.bin.chmod(0o755)
        self.log = tmp / "calls.jsonl"
        self.env = {
            "HARNESS_CLAUDE_BIN": str(self.bin),
            "FAKE_CLAUDE_PLAN": json.dumps(plan),
            "FAKE_CLAUDE_LOG": str(self.log),
            "FAKE_CLAUDE_COUNTER": str(tmp / "counter"),
            "MAX_SESSIONS": "10",
            "STALL_LIMIT": "10",
            "MAX_ATTEMPTS": "10",
        }

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


def loop_repo(toy_factory) -> ToyRepo:  # type: ignore[no-untyped-def]
    repo: ToyRepo = toy_factory(with_feature_test=False)
    repo.set_features(
        feature(
            "F001", change=None, status="idea", reqs=[], acceptance_tests=[], title="Signed commits"
        ),
        feature("F002", title="Skeleton"),
        feature("F003", title="Next thing", depends_on=["F002"], priority=20),
    )
    repo.lock()
    repo.commit("plan features")
    return repo


def run_loop(repo: ToyRepo, fake: Fake, **env: str):  # type: ignore[no-untyped-def]
    return run_script(repo.path, "run_agent_loop.py", env={**fake.env, **env})


def sessions(repo: ToyRepo) -> list[dict[str, Any]]:
    path = repo.path / "harness/logs/sessions.jsonl"
    return (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if path.exists()
        else []
    )


def test_h18_builds_change_with_initializer_then_coding(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass", "cost": 0.2, "turns": 4}])
    result = run_loop(repo, fake)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "stopped because: change_complete" in result.stdout
    calls = fake.calls()
    assert [c["role"] for c in calls] == ["initializer", "coding"]
    assert "Your feature for this session: F002" in calls[0]["prompt"]
    assert "Your feature for this session: F003" in calls[1]["prompt"]
    argv = calls[0]["argv"]
    for expected in (
        "--output-format",
        "--setting-sources",
        "project",
        "--permission-mode",
        "dontAsk",
        "--max-turns",
    ):
        assert expected in argv
    assert argv[argv.index("--disallowedTools") + 1 :][:2] == ["WebFetch", "WebSearch"]
    assert calls[0]["claudecode"] is None and calls[0]["child"] is None
    records = sessions(repo)
    assert [(r["role"], r["feature"], r["verify"]) for r in records] == [
        ("initializer", "F002", "passed"),
        ("coding", "F003", "passed"),
    ]
    assert records[0]["turns"] == 4 and records[0]["cost_usd"] == 0.2
    assert repo.feature("F002")["status"] == "done" and repo.feature("F003")["status"] == "done"
    assert repo.feature("F001")["status"] == "idea"
    assert run_script(repo.path, "integrity.py", "check").returncode == 0


def test_h18_initializer_feature_is_chosen_by_change_not_id(toy_factory) -> None:  # type: ignore[no-untyped-def]
    import common

    loop = common.load_harness_module("run_agent_loop")
    repo = loop_repo(toy_factory)
    cfg = common.load_config(repo.path)
    document = repo.features()
    document["features"].append(feature("F000", change="0009-other", title="Other change"))
    marker = loop.initializer_feature(document, cfg)
    assert marker["id"] == "F002"
    document["features"][1]["priority"] = 50
    document["features"].append(feature("F004", title="Lower number first", priority=1))
    assert loop.initializer_feature(document, cfg)["id"] == "F004"


def test_h18_stops_on_max_sessions(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = run_loop(repo, fake, MAX_SESSIONS="2")
    assert result.returncode == 1 and "stopped because: max_sessions" in result.stdout
    assert len(sessions(repo)) == 2 and len(fake.calls()) == 2


def test_h18_stops_on_cost_budget(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "noop", "cost": 0.6}])
    result = run_loop(repo, fake, MAX_COST_USD="1.0")
    assert "stopped because: cost_budget" in result.stdout
    assert len(sessions(repo)) == 2


def test_h18_stops_on_stall_limit(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = run_loop(repo, fake, STALL_LIMIT="2")
    assert "stopped because: stall_limit" in result.stdout
    assert len(sessions(repo)) == 2


def test_h18_max_attempts_writes_question_and_blocks(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "fail"}])
    result = run_loop(repo, fake, MAX_ATTEMPTS="2")
    assert "stopped because: blocked_by_questions" in result.stdout, result.stdout
    assert len(sessions(repo)) == 2
    blocked = repo.feature("F002")
    assert blocked["status"] == "blocked" and blocked["blocked_by"] == "Q-001"
    questions = repo.read("harness/questions.md")
    assert "## Q-001: F002 did not pass after 2 sessions" in questions
    assert "feature F002, change 0001-toy" in questions and "feature tests" in questions
    assert repo.git("status", "--porcelain") == ""
    assert run_script(repo.path, "integrity.py", "check").returncode == 0


def test_h18_open_question_blocks_everything(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    repo.write(
        "harness/questions.md",
        repo.read("harness/questions.md")
        + "\n## Q-001: Which skeleton?\n- Status: open\n- Asked: 2026-11-28 by coding, feature F002, change 0001-toy\n",
    )
    repo.commit("question")
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_loop(repo, fake)
    assert "stopped because: blocked_by_questions" in result.stdout
    assert fake.calls() == []


def test_h18_stops_on_dirty_tree_after_session(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "dirty"}])
    result = run_loop(repo, fake)
    assert "stopped because: dirty_tree" in result.stdout
    assert sessions(repo)[0]["clean_tree"] is False


@pytest.mark.parametrize("kind", ["error", "bad_json"])
def test_h18_failed_sessions_are_logged(toy_factory, tmp_path, kind: str) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": kind}])
    result = run_loop(repo, fake, STALL_LIMIT="1")
    assert "stopped because: stall_limit" in result.stdout
    (record,) = sessions(repo)
    assert record["verify"] == "failed"
    assert record["is_error"] is True if kind == "error" else "unparseable" in record["error"]


def test_h18_refuses_on_main_dirty_unapproved_and_locked(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    repo.write("src/toy/wip.py", "X = 1\n")
    dirty = run_loop(repo, fake)
    assert dirty.returncode == 2 and "not clean" in dirty.stderr
    (repo.path / "src/toy/wip.py").unlink()
    lock = repo.path / "harness/state/loop.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()))
    locked = run_loop(repo, fake)
    assert locked.returncode == 2 and "another loop is running" in locked.stderr
    lock.write_text("999999")
    assert "stopped because" in run_loop(repo, fake, MAX_SESSIONS="0").stdout
    repo.git("switch", "-q", "main")
    on_main = run_loop(repo, fake)
    assert on_main.returncode == 2 and "never runs on main" in on_main.stderr
    assert fake.calls() == []


@pytest.mark.parametrize("marker", ["CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION"])
@pytest.mark.parametrize("script", ["run_agent_loop.py", "plan.py"])
def test_refuses_inside_claude_code(toy: ToyRepo, tmp_path, marker: str, script: str) -> None:  # type: ignore[no-untyped-def]
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    args = [] if script == "run_agent_loop.py" else ["anything", "--class", "minor"]
    result = run_script(toy.path, script, *args, env={**fake.env, marker: "1"})
    assert result.returncode == 2
    assert "plain terminal" in result.stderr and marker in result.stderr
    assert fake.calls() == []


def test_dry_run_shows_first_session(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_script(repo.path, "run_agent_loop.py", "--dry-run", env=fake.env)
    assert "[dry run] session 1: role initializer, feature F002" in result.stdout
    assert fake.calls() == []


def test_plan_draft_mode_creates_change_and_runs_planner(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.git("switch", "-q", "main")
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = run_script(
        toy.path,
        "plan.py",
        "Add a greeting command",
        "--class",
        "major",
        env=fake.env,
        role="owner",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert toy.git("branch", "--show-current").strip() == "change/0002-add-a-greeting-command"
    (call,) = fake.calls()
    assert call["role"] == "planner"
    assert (
        "Mode: draft." in call["prompt"]
        and "Request from the owner: Add a greeting command" in call["prompt"]
    )
    assert "approve 0002 --gate 1" in result.stdout
    assert sessions(toy)[0]["mode"] == "draft"


def test_plan_detail_mode_for_minor(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.git("switch", "-q", "main")
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = run_script(
        toy.path,
        "plan.py",
        "Tweak",
        "--class",
        "minor",
        "--slug",
        "tweak",
        env=fake.env,
        role="owner",
    )
    # A noop planner leaves the change in draft: unfinished, no gate 2 hint (harness 1.4.0).
    assert result.returncode == 1, result.stderr
    assert "UNFINISHED: change is draft, not ready-for-gate-2" in result.stdout
    assert "Mode: detail." in fake.calls()[0]["prompt"]
    again = run_script(toy.path, "plan.py", "notes", "--change", "0001", env=fake.env, role="owner")
    assert again.returncode == 2 and "nothing to plan" in again.stderr


def _string_constants(tree: ast.AST) -> list[tuple[int, str]]:
    docstrings: set[int] = set()
    help_values: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef | ast.AsyncFunctionDef)
            and node.body
        ):
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
        if isinstance(node, ast.keyword) and node.arg in ("help", "description"):
            for sub in ast.walk(node.value):
                help_values.add(id(sub))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and id(node) not in help_values
    ]


def test_no_literal_feature_ids_in_harness_code() -> None:
    offenders: list[str] = []
    for path in sorted([*(ROOT / "harness").glob("*.py"), *(ROOT / ".claude/hooks").glob("*.py")]):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, value in _string_constants(tree):
            if __import__("re").search(r"\bF\d{3,}\b", value):
                offenders.append(f"{path.relative_to(ROOT)}:{line}: {value!r}")
    assert not offenders, "harness code must not contain literal feature IDs:\n" + "\n".join(
        offenders
    )


def test_loop_reports_change_complete_at_the_session_limit(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """F013 (change 0004): the last feature built in the last allowed session."""
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_loop(repo, fake, MAX_SESSIONS="2")
    assert result.returncode == 0, result.stdout
    assert "stopped because: change_complete" in result.stdout
