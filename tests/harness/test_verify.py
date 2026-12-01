"""H10 to H13: verify_feature.py."""

from __future__ import annotations

import json

from conftest import FEATURE_TEST, ToyRepo, feature, run_script


def verify(repo: ToyRepo, *args: str, role: str = "coding"):  # type: ignore[no-untyped-def]
    return run_script(repo.path, "verify_feature.py", *args, role=role)


def test_h10_unknown_feature(toy: ToyRepo) -> None:
    result = verify(toy, "F999")
    assert result.returncode == 2 and "unknown feature" in result.stderr


def test_h10_unmet_dependencies(toy: ToyRepo) -> None:
    toy.set_features(feature(), feature("F002", depends_on=["F001"]))
    toy.lock()
    toy.write("tests/features/test_F002_x.py", FEATURE_TEST)
    toy.commit("F002: x")
    result = verify(toy, "F002")
    assert result.returncode == 2 and "depends on features that do not pass: F001" in result.stderr


def test_h10_missing_feature_test(toy_factory) -> None:  # type: ignore[no-untyped-def]
    repo = toy_factory(with_feature_test=False)
    result = verify(repo, "F001")
    assert result.returncode == 2 and "tests/features/test_F001_" in result.stderr


def test_h10_blocked_feature(toy: ToyRepo) -> None:
    toy.set_features(feature(status="blocked", blocked_by="Q-001"))
    toy.commit("block")
    result = verify(toy, "F001")
    assert result.returncode == 2 and "status blocked" in result.stderr


def test_h10_open_question_blocks(toy: ToyRepo) -> None:
    toy.write(
        "harness/questions.md",
        toy.read("harness/questions.md")
        + "\n## Q-001: Which answer?\n- Status: open\n- Asked: 2026-11-27 by coding, feature F001, change 0001-toy\n",
    )
    toy.commit("question")
    result = verify(toy, "F001")
    assert result.returncode == 2 and "Q-001" in result.stderr
    assert verify(toy, "--next").returncode == 1


def test_h10_wrong_branch(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "-c", "other")
    result = verify(toy, "F001")
    assert result.returncode == 2 and "belongs to change/0001-toy" in result.stderr


def test_h10_dirty_tree(toy: ToyRepo) -> None:
    toy.write("src/toy/extra.py", "X = 1\n")
    result = verify(toy, "F001")
    assert result.returncode == 2 and "not clean" in result.stderr


def test_h11_success_sets_fields_freezes_and_is_idempotent(toy: ToyRepo) -> None:
    implementation = toy.head()
    result = verify(toy, "F001")
    assert result.returncode == 0, result.stdout + result.stderr
    entry = toy.feature("F001")
    assert entry["status"] == "done" and entry["passes"] is True
    assert entry["verified_commit"] == implementation and entry["verified_at"]
    lock = json.loads(toy.read("harness/protected.lock"))
    assert lock["frozen"]["tests/features/test_F001_answer.py"]["feature"] == "F001"
    assert toy.git("log", "-1", "--format=%s").strip() == "F001: verified"
    assert "Harness-Feature: F001" in toy.git("log", "-1", "--format=%b")
    assert toy.git("status", "--porcelain") == ""
    head = toy.head()
    again = verify(toy, "F001")
    assert again.returncode == 0 and "already verified" in again.stdout
    assert toy.head() == head and toy.feature("F001") == entry
    assert run_script(toy.path, "integrity.py", "check").returncode == 0


def test_h12_failing_acceptance_test_leaves_feature_untouched(toy: ToyRepo) -> None:
    toy.write("src/toy/__init__.py", "def answer() -> int:\n    return 41\n")
    toy.commit("F001: wrong answer")
    result = verify(toy, "F001")
    assert result.returncode == 1 and "acceptance tests" in result.stdout
    assert toy.feature("F001")["passes"] is False
    log = [json.loads(line) for line in toy.read("harness/logs/verify.jsonl").splitlines()]
    assert log[-1]["feature"] == "F001" and log[-1]["ok"] is False
    assert log[-1]["step"] == "acceptance tests"


def test_h13_regression_detects_broken_passing_feature(toy: ToyRepo) -> None:
    assert verify(toy, "F001").returncode == 0
    assert verify(toy, "--regression").returncode == 0
    toy.write("src/toy/__init__.py", "def answer() -> int:\n    return 0\n")
    toy.commit("break")
    result = verify(toy, "--regression")
    assert result.returncode == 1 and "FAILED" in result.stdout


def test_reporting_modes(toy: ToyRepo) -> None:
    toy.set_features(
        feature(), feature("F002", priority=5), feature("F003", priority=1, depends_on=["F001"])
    )
    toy.lock()
    toy.commit("more")
    assert verify(toy, "--next").stdout.startswith("F002")
    assert verify(toy, "--remaining").stdout.strip() == "3"
    assert verify(toy, "--passing-count").stdout.strip() == "0"
    short = verify(toy, "--status", "--short").stdout
    assert "done 0/3" in short and "0001-toy" in short
    status = json.loads(verify(toy, "--status", "--json").stdout)
    assert [row["id"] for row in status["features"]] == ["F001", "F002", "F003"]
