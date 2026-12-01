"""Harness 1.4.0: a red regression together with an open question stops the loop at once."""

from __future__ import annotations

from pathlib import Path

from test_loop_and_plan import Fake, run_loop

from conftest import FEATURE_TEST, ToyRepo, feature, run_script

QUESTION = (
    "\n## Q-001: Which greeting?\n- Status: open\n"
    "- Asked: 2026-11-30 by coding, feature F003, change 0001-toy\n"
)


def red_repo(toy: ToyRepo, *, question: bool) -> ToyRepo:
    """F001 done, F002 buildable, then the base breaks (F001's acceptance test fails)."""
    verified = run_script(toy.path, "verify_feature.py", "F001", role="coding")
    assert verified.returncode == 0, verified.stdout
    document = toy.features()
    toy.set_features(*document["features"], feature("F002", title="Next", priority=20))
    toy.write("tests/features/test_F002_next.py", FEATURE_TEST)
    toy.lock()
    toy.commit("plan F002")
    # A different size than the original, so a cached .pyc from the same second is not reused.
    toy.write("src/toy/__init__.py", "def answer() -> int:\n    return 40 + 1  # broken\n")
    toy.commit("F002: break the base")
    if question:
        toy.write("harness/questions.md", toy.read("harness/questions.md") + QUESTION)
        toy.commit("question")
    return toy


def test_red_regression_with_open_question_stops_before_any_session(
    toy: ToyRepo, tmp_path: Path
) -> None:
    repo = red_repo(toy, question=True)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_loop(repo, fake)
    assert result.returncode == 1
    assert "stopped because: red_regression_with_open_question" in result.stdout
    assert "Q-001 is open" in result.stdout
    assert "test_answer" in result.stdout or "acceptance" in result.stdout
    assert fake.calls() == []


def test_red_regression_without_question_goes_to_the_session(toy: ToyRepo, tmp_path: Path) -> None:
    repo = red_repo(toy, question=False)
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    env = {"MAX_SESSIONS": "1"}
    result = run_loop(repo, fake, **env)
    assert "red_regression_with_open_question" not in result.stdout
    (call,) = fake.calls()
    assert "The regression set is red before this session starts" in call["prompt"]


def test_open_question_with_green_regression_does_not_stop(toy: ToyRepo, tmp_path: Path) -> None:
    verified = run_script(toy.path, "verify_feature.py", "F001", role="coding")
    assert verified.returncode == 0
    toy.set_features(*toy.features()["features"], feature("F002", title="Next", priority=20))
    toy.write("harness/questions.md", toy.read("harness/questions.md") + QUESTION)
    toy.lock()
    toy.commit("plan F002 and question")
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_loop(toy, fake)
    assert "red_regression_with_open_question" not in result.stdout
    assert [c["role"] for c in fake.calls()] == ["coding"]


def test_feature_over_the_diff_cap_gets_a_split_question_at_once(
    toy_factory, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Harness 1.4.0: over the cap, the loop asks to split the feature; it never raises the cap."""
    repo: ToyRepo = toy_factory(with_feature_test=False)
    text = repo.read("pyproject.toml")
    repo.write(
        "pyproject.toml",
        text.replace("[tool.harness.verify]\n", "[tool.harness.verify]\nmax_diff_lines = 20\n"),
    )
    repo.lock()
    repo.commit("cap")
    fake = Fake(tmp_path / "fake", [{"kind": "big", "lines": 40}])
    result = run_loop(repo, fake)
    assert "stopped because: blocked_by_questions" in result.stdout
    assert len(fake.calls()) == 1  # no second attempt on the oversized feature
    questions = repo.read("harness/questions.md")
    assert "## Q-001: Split F001: over the diff size cap" in questions
    assert "more than the cap of 20" in questions
    feature_entry = repo.features()["features"][0]
    assert feature_entry["status"] == "blocked" and feature_entry["blocked_by"] == "Q-001"
    assert "max_diff_lines = 20" in repo.read("pyproject.toml")
