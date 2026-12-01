"""H01 to H05 and further guard_edit cases (fail closed, outside repo, symlinks, planner rules)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hooktools import edit_payload, run_hook

from conftest import ToyRepo, run_script

AGENT_ROLES = ("planner", "initializer", "coding", "reviewer", None)


def guard(repo: ToyRepo, rel: str, role: str | None, tool: str = "Write", **tool_input):  # type: ignore[no-untyped-def]
    return run_hook("guard_edit", edit_payload(repo.path, rel, tool, **tool_input), repo.path, role)


def test_h01_coding_cannot_edit_acceptance_tests(toy: ToyRepo) -> None:
    result = guard(
        toy,
        "tests/acceptance/core/test_answer.py",
        "coding",
        "Edit",
        old_string="42",
        new_string="41",
    )
    assert result.returncode == 2
    assert "INV-001" in result.stderr and "harness/questions.md" in result.stderr
    log = [json.loads(line) for line in toy.read("harness/logs/hooks.jsonl").splitlines()]
    assert log[-1]["decision"] == "block" and log[-1]["rule"] == "INV-001"
    assert log[-1]["target"] == "tests/acceptance/core/test_answer.py"


def test_h02_coding_may_edit_source(toy: ToyRepo) -> None:
    result = guard(toy, "src/toy/domain/x.py", "coding")
    assert result.returncode == 0, result.stderr


def test_h03_planner_rules(toy: ToyRepo) -> None:
    assert guard(toy, "src/toy/__init__.py", "planner").returncode == 2
    assert guard(toy, "specs/core.md", "planner").returncode == 0
    assert guard(toy, "tests/acceptance/core/test_new.py", "planner").returncode == 0
    toy.git("switch", "-q", "main")
    on_main = guard(toy, "specs/core.md", "planner")
    assert on_main.returncode == 2 and "change branch" in on_main.stderr


@pytest.mark.parametrize(
    "rel",
    [
        "INVARIANTS.md",
        "harness/common.py",
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".github/workflows/ci.yml",
        "pyproject.toml",
    ],
)
def test_h04_only_owner_edits_harness_files(toy: ToyRepo, rel: str) -> None:
    for role in AGENT_ROLES:
        result = guard(toy, rel, role)
        assert result.returncode == 2, (role, rel, result.stderr)
    assert guard(toy, rel, "owner").returncode == 0


def test_h05_coding_cannot_edit_frozen_feature_test(toy: ToyRepo) -> None:
    path = "tests/features/test_F001_answer.py"
    assert guard(toy, path, "coding").returncode == 0
    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    result = guard(toy, path, "coding", "Edit", old_string="int", new_string="object")
    assert result.returncode == 2 and "frozen" in result.stderr.lower()
    assert guard(toy, "tests/features/test_F001_other.py", "coding").returncode == 0


def test_writes_outside_the_repository(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    home_settings = str(Path("~/.claude/settings.json").expanduser())
    payload = edit_payload(toy.path, "x")
    payload["tool_input"]["file_path"] = home_settings
    result = run_hook("guard_edit", payload, toy.path, "coding")
    assert result.returncode == 2 and "outside the repository" in result.stderr
    payload["tool_input"]["file_path"] = str(tmp_path / "scratch.txt")
    assert run_hook("guard_edit", payload, toy.path, "coding").returncode == 0


def test_symlink_to_protected_file_is_blocked(toy: ToyRepo) -> None:
    (toy.path / "src/toy/notes.md").symlink_to(toy.path / "INVARIANTS.md")
    result = guard(toy, "src/toy/notes.md", "coding")
    assert result.returncode == 2 and "INVARIANTS.md" in result.stderr


def test_relative_path_resolves_against_cwd(toy: ToyRepo) -> None:
    payload = edit_payload(toy.path, "x")
    payload["tool_input"]["file_path"] = "../acceptance/core/test_answer.py"
    payload["cwd"] = str(toy.path / "tests/features")
    assert run_hook("guard_edit", payload, toy.path, "coding").returncode == 2


def test_planner_feature_list_volatile_fields(toy: ToyRepo) -> None:
    doc = toy.features()
    doc["features"].append({**doc["features"][0], "id": "F002"})
    ok = guard(toy, "feature_list.json", "planner", content=json.dumps(doc))
    assert ok.returncode == 0, ok.stderr
    doc["features"][0]["passes"] = True
    bad = guard(toy, "feature_list.json", "planner", content=json.dumps(doc))
    assert bad.returncode == 2 and "F001.passes" in bad.stderr
    edit = guard(
        toy,
        "feature_list.json",
        "planner",
        "Edit",
        old_string='"status": "todo"',
        new_string='"status": "done"',
    )
    assert edit.returncode == 2 and "not a planner move" in edit.stderr
    drop = guard(
        toy,
        "feature_list.json",
        "planner",
        "Edit",
        old_string='"status": "todo"',
        new_string='"status": "dropped"',
    )
    assert drop.returncode == 0, drop.stderr
    assert guard(toy, "feature_list.json", "coding", content=json.dumps(doc)).returncode == 2


def test_planner_adr_must_be_new_and_proposed(toy: ToyRepo) -> None:
    good = guard(
        toy, "docs/adr/0009-new.md", "planner", content="# 0009. New\n\n- Status: proposed\n"
    )
    assert good.returncode == 0, good.stderr
    accepted = guard(
        toy, "docs/adr/0009-new.md", "planner", content="# 0009. New\n\n- Status: accepted\n"
    )
    assert accepted.returncode == 2 and "proposed" in accepted.stderr
    existing = guard(toy, "docs/adr/0001-record-architecture-decisions.md", "planner", content="x")
    assert existing.returncode == 2


def test_reviewer_writes_only_review_md(toy: ToyRepo) -> None:
    assert guard(toy, "changes/0001-toy/review.md", "reviewer").returncode == 0
    assert guard(toy, "changes/0001-toy/proposal.md", "reviewer").returncode == 2


def test_missing_path_fails_closed(toy: ToyRepo) -> None:
    payload = {"tool_name": "NotebookEdit", "tool_input": {"cell_id": "1"}, "cwd": str(toy.path)}
    assert run_hook("guard_edit", payload, toy.path, "coding").returncode == 2
    assert run_hook("guard_edit", payload, toy.path, "owner").returncode == 0


def test_notebook_path_is_checked(toy: ToyRepo) -> None:
    payload = {
        "tool_name": "NotebookEdit",
        "tool_input": {"notebook_path": str(toy.path / "INVARIANTS.md")},
        "cwd": str(toy.path),
    }
    assert run_hook("guard_edit", payload, toy.path, "coding").returncode == 2


def test_hook_error_fails_closed_except_owner(toy: ToyRepo) -> None:
    coding = run_hook("guard_edit", "{not json", toy.path, "coding")
    assert coding.returncode == 2 and "fail closed" in coding.stderr
    owner = run_hook("guard_edit", "{not json", toy.path, "owner")
    assert owner.returncode == 0 and "WARNING" in owner.stderr
    log = [json.loads(line) for line in toy.read("harness/logs/hooks.jsonl").splitlines()]
    assert [entry["decision"] for entry in log[-2:]] == ["error", "error"]
