"""H26 to H30 (change 0001): approval record, lifecycle-aware integrity, branch resolution."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from hooktools import edit_payload, run_hook

import common
from conftest import PROPOSAL, ToyRepo, run_script

integrity = common.load_harness_module("integrity")
CI = {"GITHUB_ACTIONS": "true"}


def lifecycle(repo: ToyRepo, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    return integrity.classify(repo.path, common.load_config(repo.path), env or {})


def lifecycle_cli(repo: ToyRepo, **env: str) -> tuple[int, dict]:  # type: ignore[type-arg]
    result = run_script(repo.path, "integrity.py", "check", "--lifecycle", "--json", env=env)
    return result.returncode, json.loads(result.stdout)


def new_draft_change(repo: ToyRepo, slug: str = "other", cls: str = "minor") -> str:
    repo.git("switch", "-q", "main")
    result = run_script(repo.path, "change.py", "new", slug, "--class", cls, role="owner")
    assert result.returncode == 0, result.stderr
    return f"0002-{slug}"


def planner_edits(repo: ToyRepo, change_id: str | None = None) -> None:
    if change_id:
        proposal = f"changes/{change_id}/proposal.md"
        repo.write(proposal, repo.read(proposal) + "\nPlanner notes.\n")
    repo.write("specs/core.md", repo.read("specs/core.md") + "\n<!-- planner edit -->\n")
    repo.write("tests/acceptance/core/test_new.py", "def test_new():\n    pass\n")


# --- H28: branch resolution -------------------------------------------------


def test_h28_attached_branch_ignores_environment(toy: ToyRepo) -> None:
    env = {**CI, "GITHUB_HEAD_REF": "change/0009-x", "GITHUB_REF": "refs/heads/other"}
    assert common.resolve_branch(toy.path, env) == "change/0001-toy"
    toy.git("switch", "-q", "main")
    assert common.resolve_branch(toy.path, env) == "main"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (
            {**CI, "GITHUB_HEAD_REF": "change/0002-skeleton", "GITHUB_REF": "refs/pull/7/merge"},
            "change/0002-skeleton",
        ),
        (
            {**CI, "GITHUB_HEAD_REF": "", "GITHUB_REF": "refs/heads/change/0002-skeleton"},
            "change/0002-skeleton",
        ),
        ({**CI, "GITHUB_REF": "refs/heads/main"}, "main"),
        ({**CI, "GITHUB_REF": "refs/pull/7/merge"}, None),
        ({**CI, "GITHUB_REF": "refs/tags/v1.0.0"}, None),
        ({**CI, "GITHUB_REF": "refs/heads/"}, None),
        ({**CI, "GITHUB_HEAD_REF": "   "}, None),
        (CI, None),
        ({}, None),
        ({"GITHUB_HEAD_REF": "change/0002-skeleton"}, None),
        ({"GITHUB_ACTIONS": "false", "GITHUB_REF": "refs/heads/main"}, None),
    ],
)
def test_h28_detached_head_uses_ci_variables(
    toy: ToyRepo, env: dict[str, str], expected: str | None
) -> None:
    toy.git("checkout", "-q", "--detach")
    assert common.resolve_branch(toy.path, env) == expected


# --- H27: never lenient on main -------------------------------------------------


def test_h27_main_is_always_strict(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "main")
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    for env in (
        {},
        {"GITHUB_HEAD_REF": "change/0001-toy"},
        {"GITHUB_REF": "refs/heads/change/0001-toy"},
    ):
        life = lifecycle(toy, env)
        assert life.branch == "main" and not life.lenient and life.blocking, env
    toy.git("checkout", "-q", "--detach")
    life = lifecycle(toy, {**CI, "GITHUB_REF": "refs/heads/main"})
    assert life.branch == "main" and not life.lenient and life.blocking
    code, data = lifecycle_cli(toy, GITHUB_ACTIONS="true", GITHUB_REF="refs/heads/main")
    assert code == 1 and data["lenient"] is False


def test_h27_detached_change_name_without_folder_on_main_is_strict(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "main")
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    toy.git("checkout", "-q", "--detach")
    life = lifecycle(toy, {**CI, "GITHUB_HEAD_REF": "change/0001-toy"})
    assert life.branch == "change/0001-toy" and not life.lenient and life.blocking


# --- H29: lenient before gate 2 for planner paths only --------------------------


def test_h29_planner_edits_are_pending_before_gate2(toy: ToyRepo) -> None:
    change_id = new_draft_change(toy)
    planner_edits(toy, change_id)
    life = lifecycle(toy)
    assert life.lenient and life.change == change_id
    assert life.blocking == []
    assert any("specs/core.md" in line for line in life.pending_gate2)
    assert any("tests/acceptance/core/test_new.py" in line for line in life.pending_gate2)
    assert any(f"changes/{change_id}/proposal.md" in line for line in life.pending_gate2)
    code, data = lifecycle_cli(toy)
    assert code == 0 and data["pending_gate2"]
    assert run_script(toy.path, "integrity.py", "check").returncode == 1  # strict mode unchanged


def test_h29_other_protected_paths_stay_blocking(toy: ToyRepo) -> None:
    new_draft_change(toy)
    planner_edits(toy)
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.write("docs/adr/0001-record-architecture-decisions.md", "rewritten\n")
    life = lifecycle(toy)
    assert {line.split()[1] for line in life.blocking} == {
        "INVARIANTS.md",
        "docs/adr/0001-record-architecture-decisions.md",
    }
    assert lifecycle_cli(toy)[0] == 1


def test_h29_pre_commit_and_check_all_follow_the_lifecycle(toy: ToyRepo) -> None:
    from test_checks import git_hooked

    new_draft_change(toy)
    toy.git(
        "config", "core.hooksPath", str(Path(__file__).resolve().parents[2] / "harness/git-hooks")
    )
    planner_edits(toy)
    toy.git("add", "-A")
    accepted = git_hooked(toy, "commit", "-q", "-m", "0002: planner work", role="planner")
    assert accepted.returncode == 0, accepted.stderr
    assert run_script(toy.path, "check_all.py", "--steps", "integrity").returncode == 0
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.git("add", "-A")
    refused = git_hooked(toy, "commit", "-q", "-m", "0002: sneaky", role="planner")
    assert refused.returncode != 0 and "INVARIANTS.md" in refused.stderr


# --- H26: the record, not proposal.md, decides --------------------------------


def test_h26_rewriting_status_after_gate2_keeps_the_check_strict(toy: ToyRepo) -> None:
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("status: approved", "status: draft").replace(
            "gate2_approved_at: 2026-11-27T10:00:00+00:00", "gate2_approved_at: null"
        ),
    )
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    life = lifecycle(toy)
    assert not life.lenient
    assert any("specs/core.md" in line for line in life.blocking)
    assert any("proposal.md" in line for line in life.blocking)
    errors = "\n".join(
        json.loads(run_script(toy.path, "change.py", "validate", "0001", "--json").stdout)["errors"]
    )
    assert "disagrees with harness/approvals.json" in errors


def test_h26_validate_reports_any_record_mismatch(toy: ToyRepo) -> None:
    toy.set_approval("0001-toy", gate2="2026-11-28T09:00:00+00:00")
    errors = "\n".join(
        json.loads(run_script(toy.path, "change.py", "validate", "0001", "--json").stdout)["errors"]
    )
    assert "gate2_approved_at" in errors and "only change.py approve records gates" in errors


# --- H30: strict without a folder or with a final state; who writes the record ---


def test_h30_branch_without_change_folder_is_strict(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "-c", "change/0099-ghost")
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    life = lifecycle(toy)
    assert not life.lenient and life.blocking


def test_h30_final_change_is_strict(toy_factory) -> None:  # type: ignore[no-untyped-def]
    repo: ToyRepo = toy_factory()
    change_id = new_draft_change(repo)
    repo.set_approval(change_id, final="withdrawn")
    planner_edits(repo)
    assert not lifecycle(repo).lenient


def test_h30_only_owner_approve_writes_the_record(toy: ToyRepo) -> None:
    change_id = new_draft_change(toy, "big", "major")
    before = toy.read("harness/approvals.json")
    for role in ("planner", "coding", "reviewer", None):
        refused = run_script(toy.path, "change.py", "approve", "0002", "--gate", "1", role=role)
        assert refused.returncode == 2 and "owner only" in refused.stderr
    assert toy.read("harness/approvals.json") == before
    approved = run_script(toy.path, "change.py", "approve", "0002", "--gate", "1", role="owner")
    assert approved.returncode == 0, approved.stdout + approved.stderr
    record = json.loads(toy.read("harness/approvals.json"))["changes"][change_id]
    assert record["gate1"] and record["gate2"] is None
    assert "Harness-Lock: owner" in toy.git("log", "-1", "--format=%b")
    assert run_script(toy.path, "integrity.py", "check").returncode == 0
    payload = edit_payload(toy.path, "harness/approvals.json", content="{}")
    assert run_hook("guard_edit", payload, toy.path, "planner").returncode == 2


def test_h30_ready_and_loop_read_the_record(toy: ToyRepo) -> None:
    change_id = new_draft_change(toy, "big", "major")
    proposal = toy.read(f"changes/{change_id}/proposal.md").replace(
        "status: draft", "status: proposal-approved"
    )
    toy.write(f"changes/{change_id}/proposal.md", proposal)
    toy.commit("fake gate 1 in proposal.md")
    ready = run_script(toy.path, "change.py", "ready", "0002", role="planner")
    assert ready.returncode == 2 and "gate 1 must be approved first" in ready.stderr
    toy.git("switch", "-q", "change/0001-toy")
    toy.set_approval("0001-toy", gate2=None)
    toy.lock()
    toy.commit("record without gate 2")
    loop = run_script(toy.path, "run_agent_loop.py", env={"HARNESS_CLAUDE_BIN": os.devnull})
    assert loop.returncode == 2 and "no gate 2" in loop.stderr


def test_reviewer_findings_record_and_ci_routes(toy_factory) -> None:  # type: ignore[no-untyped-def]
    """Review of change 0001: the routes a non-owner could use to get the lenient mode."""
    repo: ToyRepo = toy_factory()
    change_id = new_draft_change(repo)
    planner_edits(repo, change_id)
    assert lifecycle(repo).lenient
    # a sibling branch and folder made by a planner have no owner record: strict
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "planner work")
    repo.git("switch", "-q", "-c", "change/0099-sibling")
    repo.write("changes/0099-sibling/proposal.md", "x\n")
    repo.write("specs/core.md", repo.read("specs/core.md") + "\n")
    assert not lifecycle(repo).lenient
    repo.git("checkout", "-q", "--", "specs/core.md")
    (repo.path / "changes/0099-sibling/proposal.md").unlink()
    repo.git("switch", "-q", f"change/{change_id}")
    # a detached HEAD with faked CI variables outside GitHub Actions: strict (unknown branch)
    repo.git("checkout", "-q", "--detach")
    repo.write("specs/core.md", repo.read("specs/core.md") + "\n")
    assert lifecycle(repo, {"GITHUB_HEAD_REF": f"change/{change_id}"}).branch is None
    assert lifecycle(repo, {**CI, "GITHUB_HEAD_REF": f"change/{change_id}"}).lenient
    repo.git("checkout", "-q", "--", "specs/core.md")
    repo.git("switch", "-q", f"change/{change_id}")
    # editing or deleting the record is blocking; without the record file everything is strict
    repo.set_approval(change_id, gate2="2026-11-28T09:00:00+00:00")
    life = lifecycle(repo)
    assert not life.lenient
    repo.git("checkout", "-q", "--", "harness/approvals.json")
    (repo.path / "harness/approvals.json").unlink()
    life = lifecycle(repo)
    assert not life.lenient and any("harness/approvals.json" in line for line in life.blocking)


def test_change_new_commits_with_hooks_installed(toy: ToyRepo) -> None:
    """The original defect: change.py new was refused by the pre-commit hook."""
    toy.git(
        "config", "core.hooksPath", str(Path(__file__).resolve().parents[2] / "harness/git-hooks")
    )
    toy.git("switch", "-q", "main")
    result = run_script(toy.path, "change.py", "new", "hooked", "--class", "minor", role="owner")
    assert result.returncode == 0, result.stdout + result.stderr
    assert toy.git("status", "--porcelain") == ""
    assert "Harness-Lock: owner" in toy.git("log", "-1", "--format=%b")


def test_approve_refuses_to_sign_unreviewed_differences(toy: ToyRepo) -> None:
    change_id = new_draft_change(toy, "big", "major")
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    toy.commit("early spec edit")
    early = run_script(toy.path, "change.py", "approve", "0002", "--gate", "1", role="owner")
    assert early.returncode == 2 and "gate 1 reviews only" in early.stderr
    toy.git("revert", "--no-edit", "HEAD")
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.commit("unlocked harness edit")
    blocked = run_script(toy.path, "change.py", "approve", "0002", "--gate", "1", role="owner")
    assert blocked.returncode == 2 and "INVARIANTS.md" in blocked.stderr
    assert json.loads(toy.read("harness/approvals.json"))["changes"][change_id]["gate1"] is None


def test_close_is_owner_only_and_merge_needs_the_record(toy: ToyRepo) -> None:
    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    assert run_script(toy.path, "change.py", "close", "0001", role="planner").returncode == 2
    proposal = toy.read("changes/0001-toy/proposal.md").replace(
        "status: approved", "status: implemented"
    )
    toy.write("changes/0001-toy/proposal.md", proposal)
    toy.commit("fake implemented")
    merged = run_script(toy.path, "change.py", "mark-merged", "0001", role="owner")
    assert merged.returncode == 2 and "mark-merged needs both" in merged.stderr


def test_config_is_pending_before_gate2_and_strict_on_main(toy: ToyRepo) -> None:
    """0007: config/ behaves like specs/; deploy/ is not locked at all."""
    new_draft_change(toy)
    toy.write("config/copy/sk.toml", '[plan]\nheader = "x"\n')
    toy.write("deploy/app.service", "[Unit]\n")
    life = lifecycle(toy)
    assert life.lenient and life.blocking == []
    assert any("config/copy/sk.toml" in line for line in life.pending_gate2)
    assert not any("deploy/" in line for line in life.pending_gate2 + life.blocking)
    toy.git("add", "-A")
    toy.git("stash", "-q")
    toy.git("switch", "-q", "main")
    toy.git("stash", "pop", "-q")
    life = lifecycle(toy)
    assert not life.lenient
    assert [line.split()[1] for line in life.blocking] == ["config/copy/sk.toml"]
