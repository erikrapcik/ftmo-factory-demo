"""H15 and H16: change.py lifecycle, validation and approval."""

from __future__ import annotations

import json

import pytest

from conftest import PROPOSAL, SPEC_CORE, ToyRepo, feature, run_script


def change(repo: ToyRepo, *args: str, role: str | None = "planner"):  # type: ignore[no-untyped-def]
    return run_script(repo.path, "change.py", *args, role=role)


def validate(repo: ToyRepo, ref: str = "0001") -> dict:  # type: ignore[type-arg]
    result = change(repo, "validate", ref, "--json")
    data = json.loads(result.stdout)
    assert result.returncode == (0 if data["ok"] else 1)
    return data


def errors(repo: ToyRepo, ref: str = "0001") -> str:
    return "\n".join(validate(repo, ref)["errors"])


def test_toy_change_validates(toy: ToyRepo) -> None:
    data = validate(toy)
    assert data["ok"], data["errors"]
    assert data["spec_diff"] == {"REQ-CORE-001": "ADDED"}


def test_h15_new_allocates_sequential_ids_with_templates_and_branch(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "main")
    first = change(toy, "new", "add-thing", "--class", "major", role="owner")
    assert first.returncode == 0, first.stderr
    assert toy.git("branch", "--show-current").strip() == "change/0002-add-thing"
    folder = toy.path / "changes/0002-add-thing"
    assert {p.name for p in folder.iterdir()} == {"proposal.md", "design.md", "review.md"}
    proposal = (folder / "proposal.md").read_text(encoding="utf-8")
    assert (
        "class: major" in proposal
        and "status: draft" in proposal
        and "id: 0002-add-thing" in proposal
    )
    assert toy.git("status", "--porcelain") == ""
    toy.git("switch", "-q", "main")
    second = change(toy, "new", "fix-thing", "--class", "fix", role="owner")
    assert second.returncode == 0, second.stderr
    assert toy.git("branch", "--show-current").strip() == "change/0003-fix-thing"
    assert not (toy.path / "changes/0003-fix-thing/design.md").exists()


def test_h15_new_rejects_bad_slug_and_dirty_tree(toy: ToyRepo) -> None:
    assert change(toy, "new", "Bad Slug", "--class", "minor", role="owner").returncode == 2
    toy.write("src/toy/x.py", "X = 1\n")
    assert change(toy, "new", "ok", "--class", "minor", role="owner").returncode == 2


def test_h15_missing_section(toy: ToyRepo) -> None:
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("## Out of scope\n\nEverything else.\n", ""),
    )
    assert "missing section '## Out of scope'" in errors(toy)


def test_h15_empty_section(toy: ToyRepo) -> None:
    toy.write("changes/0001-toy/proposal.md", PROPOSAL.replace("One function.", ""))
    assert "'## Scope' is empty" in errors(toy)


def test_h15_major_needs_design(toy: ToyRepo) -> None:
    toy.write("changes/0001-toy/proposal.md", PROPOSAL.replace("class: minor", "class: major"))
    assert "design.md is required" in errors(toy)


def test_h15_spec_impact_not_listed(toy: ToyRepo) -> None:
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("| REQ-CORE-001 | ADDED | the answer |\n", ""),
    )
    assert "REQ-CORE-001 was ADDED in specs/ but is not in the Spec impact table" in errors(toy)


def test_h15_spec_impact_wrong_kind(toy: ToyRepo) -> None:
    toy.write("changes/0001-toy/proposal.md", PROPOSAL.replace("| ADDED |", "| MODIFIED |"))
    assert "listed as MODIFIED but the diff shows ADDED" in errors(toy)


def test_h15_spec_impact_without_spec_change(toy: ToyRepo) -> None:
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("| the answer |\n", "| the answer |\n| REQ-CORE-002 | ADDED | ghost |\n"),
    )
    assert "lists REQ-CORE-002 as ADDED but specs/ shows no such change" in errors(toy)


def _many_reqs(count: int) -> str:
    extra = "".join(
        f"\n### REQ-CORE-{n:03d}: Extra {n}\nThe toy SHALL do {n}.\n\n#### Scenario: s{n}\n"
        "- GIVEN x\n- WHEN y\n- THEN z\n"
        for n in range(2, count + 2)
    )
    return SPEC_CORE + extra


def test_h15_minor_with_too_many_requirements_is_under_classified(toy: ToyRepo) -> None:
    toy.write("specs/core.md", _many_reqs(3))
    rows = "".join(f"| REQ-CORE-{n:03d} | ADDED | extra |\n" for n in range(2, 5))
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("| the answer |\n", "| the answer |\n" + rows),
    )
    assert "under-classified as minor: 4 requirements added or modified (limit 3)" in errors(toy)


def test_h15_minor_adding_dependency_is_under_classified(toy: ToyRepo) -> None:
    toy.write(
        "pyproject.toml",
        toy.read("pyproject.toml").replace("dependencies = []", 'dependencies = ["httpx>=0.27"]'),
    )
    text = errors(toy)
    assert "under-classified as minor: new runtime dependencies httpx" in text
    assert "INV-016" in text


def test_h15_minor_touching_invariants_is_under_classified(toy: ToyRepo) -> None:
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    assert "under-classified as minor: INVARIANTS.md changes" in errors(toy)


def test_h15_harness_files_need_harness_class(toy: ToyRepo) -> None:
    toy.write("harness/new_check.py", "X = 1\n")
    assert "harness files changed in a minor change: harness/new_check.py" in errors(toy)


def test_h15_fix_may_only_clarify(toy: ToyRepo) -> None:
    toy.write("changes/0001-toy/proposal.md", PROPOSAL.replace("class: minor", "class: fix"))
    assert "under-classified as fix: REQ-CORE-001 is ADDED" in errors(toy)


def test_h15_requirement_without_acceptance_test(toy: ToyRepo) -> None:
    toy.write("tests/acceptance/core/test_answer.py", "def test_plain_answer():\n    pass\n")
    assert "REQ-CORE-001 (ADDED) has no acceptance test" in errors(toy)


def test_h15_feature_with_unknown_requirement(toy: ToyRepo) -> None:
    toy.set_features(feature(reqs=["REQ-CORE-009"]))
    assert "F001 references unknown requirement REQ-CORE-009" in errors(toy)


def test_h15_clarified_scenario_and_removed_requirement(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "main")
    toy.git("merge", "-q", "--no-ff", "-m", "merge 0001", "change/0001-toy")
    assert change(toy, "new", "clarify", "--class", "fix", role="owner").returncode == 0
    toy.write(
        "specs/core.md",
        SPEC_CORE
        + "\n#### Scenario: twice\n- GIVEN the toy package\n- WHEN answer is called twice\n- THEN both are 42\n",
    )
    proposal = toy.read("changes/0002-clarify/proposal.md")
    filled = proposal.replace(
        "|---|---|---|\n", "|---|---|---|\n| REQ-CORE-001 | CLARIFIED | second scenario |\n"
    )
    toy.write("changes/0002-clarify/proposal.md", filled)
    data = validate(toy, "0002")
    assert data["spec_diff"] == {"REQ-CORE-001": "CLARIFIED"}
    assert not [e for e in data["errors"] if "Spec impact" in e or "under-classified" in e], data[
        "errors"
    ]
    toy.write("specs/core.md", SPEC_CORE.split("### REQ-CORE-001")[0])
    text = errors(toy, "0002")
    assert "listed as CLARIFIED but the diff shows REMOVED" in text
    assert "add it to specs/_retired.md" in text


def test_h16_approve_requires_owner(toy: ToyRepo) -> None:
    for role in (None, "planner", "coding", "reviewer"):
        result = change(toy, "approve", "0001", "--gate", "2", role=role)
        assert result.returncode == 2 and "owner only" in result.stderr


def _major_change(repo: ToyRepo) -> None:
    repo.git("switch", "-q", "main")
    assert change(repo, "new", "big", "--class", "major", role="owner").returncode == 0


def test_h16_gate_order_for_major(toy: ToyRepo) -> None:
    _major_change(toy)
    refused = change(toy, "approve", "0002", "--gate", "2", role="owner")
    assert refused.returncode == 2 and "approve gate 1 first" in refused.stderr
    gate1 = change(toy, "approve", "0002", "--gate", "1", role="owner")
    assert gate1.returncode == 0, gate1.stderr
    assert "status: proposal-approved" in toy.read("changes/0002-big/proposal.md")
    again = change(toy, "approve", "0002", "--gate", "1", role="owner")
    assert again.returncode == 2
    early = change(toy, "approve", "0002", "--gate", "2", role="owner")
    assert early.returncode == 2 and "needs ready-for-gate-2" in early.stderr


def test_h16_gate1_not_for_minor(toy: ToyRepo) -> None:
    result = change(toy, "approve", "0001", "--gate", "1", role="owner")
    assert result.returncode == 2 and "only to major and harness" in result.stderr


@pytest.mark.parametrize("valid", [True, False])
def test_h16_gate2_requires_validate_and_relocks(toy: ToyRepo, valid: bool) -> None:
    toy.write(
        "changes/0001-toy/proposal.md",
        PROPOSAL.replace("status: approved", "status: ready-for-gate-2").replace(
            "gate2_approved_at: 2026-11-27T10:00:00+00:00", "gate2_approved_at: null"
        ),
    )
    toy.set_approval("0001-toy", gate2=None)
    if not valid:
        toy.write("tests/acceptance/core/test_answer.py", "def test_plain_answer():\n    pass\n")
    toy.lock()
    toy.commit("ready")
    result = change(toy, "approve", "0001", "--gate", "2", role="owner")
    if valid:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "status: approved" in toy.read("changes/0001-toy/proposal.md")
        assert "Harness-Lock: owner" in toy.git("log", "-1", "--format=%b")
        assert run_script(toy.path, "integrity.py", "check").returncode == 0
    else:
        assert result.returncode == 2 and "gate 2 refused" in result.stderr


def test_close_requires_done_features_and_prints_pr(toy: ToyRepo) -> None:
    refused = change(toy, "close", "0001", role="owner")
    assert refused.returncode == 1 and "features not done: F001" in refused.stderr
    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    closed = change(toy, "close", "0001", role="owner")
    assert closed.returncode == 0, closed.stdout + closed.stderr
    assert "status: implemented" in toy.read("changes/0001-toy/proposal.md")
    assert "## Requirements" in closed.stdout and "F001 Answer" in closed.stdout
    assert change(toy, "mark-merged", "0001", role="planner").returncode == 2
    assert change(toy, "mark-merged", "0001", role="owner").returncode == 0


def test_reject_records_reason(toy: ToyRepo) -> None:
    assert change(toy, "reject", "0001", "--reason", "not needed", role="owner").returncode == 0
    assert "status: rejected" in toy.read("changes/0001-toy/proposal.md")
    assert "Reason: not needed" in toy.read("changes/0001-toy/review.md")


def test_close_of_harness_change_prints_fitting_pr_and_removes_ideas(toy: ToyRepo) -> None:
    """F003 and idea removal (change 0004)."""
    toy.git("switch", "-q", "main")
    assert (
        run_script(
            toy.path, "backlog.py", "add-idea", "Better thing", "--kind", "harness", role="owner"
        ).returncode
        == 0
    )
    toy.commit("idea")
    assert (
        change(
            toy, "new", "tune", "--class", "harness", "--from-idea", "F001", role="owner"
        ).returncode
        == 0
    )
    change_id = "0002-tune"
    filled = PROPOSAL.replace("id: 0001-toy", f"id: {change_id}").replace(
        "title: toy", "title: tune"
    )
    filled = filled.replace("class: minor", "class: harness").replace(
        "status: approved", "status: draft"
    )
    filled = filled.replace(
        "gate2_approved_at: 2026-11-27T10:00:00+00:00", "gate2_approved_at: null"
    )
    filled = filled.replace("ideas: []", "ideas: [F001]").replace("areas: [CORE]", "areas: []")
    filled = filled.replace("| REQ-CORE-001 | ADDED | the answer |\n", "")
    toy.write(f"changes/{change_id}/proposal.md", filled)
    toy.write(
        f"changes/{change_id}/design.md",
        "".join(
            f"## {name}\n\nText.\n\n"
            for name in ("Architecture", "Data", "Interfaces", "Migration", "Rollout and rollback")
        ),
    )
    toy.write(
        "harness/logs/sessions.jsonl",
        json.dumps({"change": change_id, "role": "planner", "turns": 7, "cost_usd": 0.5}) + "\n",
    )
    toy.commit("draft")
    assert change(toy, "approve", "0002", "--gate", "1", role="owner").returncode == 0
    assert change(toy, "ready", "0002", role="owner").returncode == 0
    toy.commit("ready")
    assert change(toy, "approve", "0002", "--gate", "2", role="owner").returncode == 0
    closed = change(toy, "close", "0002", role="owner")
    assert closed.returncode == 0, closed.stdout + closed.stderr
    out = closed.stdout
    assert "- none (harness change)" in out and "passed for every feature" not in out
    assert "## Backlog ideas implemented" in out and "F001 Better thing" in out
    assert "1 agent session(s) (planner 1), 7 turns, indicative cost $0.50" in out
    retired = toy.feature("F001")
    assert (retired["status"], retired["change"]) == ("retired", change_id)
    after = change(toy, "validate", "0002", "--json", role="owner")
    assert json.loads(after.stdout)["ok"], after.stdout
    assert run_script(toy.path, "checks/pr_gate.py", role="owner").returncode == 0
    assert run_script(toy.path, "backlog.py", "add-idea", "Next", role="owner").returncode == 0
    assert toy.features()["features"][-1]["id"] == "F002"  # F001 is never reused
    assert "F001" not in run_script(toy.path, "backlog.py", "list", "--status", "idea").stdout
