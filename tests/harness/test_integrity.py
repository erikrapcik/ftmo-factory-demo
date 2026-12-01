"""H08, H09 and freeze: the integrity lock."""

from __future__ import annotations

import json

from conftest import ToyRepo, run_script


def check(repo: ToyRepo) -> tuple[int, dict]:  # type: ignore[type-arg]
    result = run_script(repo.path, "integrity.py", "check", "--json")
    return result.returncode, json.loads(result.stdout)


def test_h08_clean_fixture_passes(toy: ToyRepo) -> None:
    code, data = check(toy)
    assert code == 0 and data["ok"], data


def test_h08_detects_modified_added_removed(toy: ToyRepo) -> None:
    toy.write(
        "tests/acceptance/core/test_answer.py",
        toy.read("tests/acceptance/core/test_answer.py") + "\n# x\n",
    )
    toy.write("specs/extra.md", "---\narea: CORE\n---\n")
    (toy.path / "INVARIANTS.md").unlink()
    code, data = check(toy)
    assert code == 1
    assert data["modified"] == ["tests/acceptance/core/test_answer.py"]
    assert data["added"] == ["specs/extra.md"]
    assert data["removed"] == ["INVARIANTS.md"]
    text = run_script(toy.path, "integrity.py", "check").stdout
    assert "M tests/acceptance/core/test_answer.py" in text


def test_h08_ignores_volatile_fields_and_ideas(toy: ToyRepo) -> None:
    doc = toy.features()
    doc["features"][0].update(
        status="done",
        passes=True,
        verified_at="2026-11-28T10:00:00+00:00",
        verified_commit="a" * 40,
    )
    toy.write("feature_list.json", json.dumps(doc, indent=2) + "\n")
    assert (
        run_script(toy.path, "backlog.py", "add-idea", "Signed commits", role="coding").returncode
        == 0
    )
    code, data = check(toy)
    assert code == 0, data


def test_h08_detects_non_volatile_feature_change(toy: ToyRepo) -> None:
    doc = toy.features()
    doc["features"][0]["acceptance_tests"] = []
    toy.write("feature_list.json", json.dumps(doc, indent=2) + "\n")
    code, data = check(toy)
    assert code == 1 and data["modified"] == ["feature_list.json"]


def test_h08_source_and_progress_are_not_protected(toy: ToyRepo) -> None:
    toy.write("src/toy/extra.py", "X = 1\n")
    toy.write("progress.md", toy.read("progress.md") + "\nmore\n")
    code, data = check(toy)
    assert code == 0, data


def test_h08_missing_lock_fails(toy: ToyRepo) -> None:
    (toy.path / "harness/protected.lock").unlink()
    code, data = check(toy)
    assert code == 1 and data["lock_missing"]


def test_h09_lock_requires_owner(toy: ToyRepo) -> None:
    for role in (None, "coding", "planner", "reviewer", "initializer"):
        result = run_script(toy.path, "integrity.py", "lock", role=role)
        assert result.returncode == 2, role
        assert "owner only" in result.stderr
    assert run_script(toy.path, "integrity.py", "lock", role="owner").returncode == 0


def test_freeze_only_for_verified_feature_and_never_overwrites(toy: ToyRepo) -> None:
    path = "tests/features/test_F001_answer.py"
    refused = run_script(
        toy.path, "integrity.py", "freeze", "--feature", "F001", path, role="coding"
    )
    assert refused.returncode == 2 and "not verified" in refused.stderr
    doc = toy.features()
    doc["features"][0].update(
        status="done",
        passes=True,
        verified_at="2026-11-28T10:00:00+00:00",
        verified_commit="a" * 40,
    )
    toy.write("feature_list.json", json.dumps(doc, indent=2) + "\n")
    wrong = run_script(
        toy.path, "integrity.py", "freeze", "--feature", "F001", "src/toy/__init__.py"
    )
    assert wrong.returncode == 2 and "not a test file" in wrong.stderr
    assert run_script(toy.path, "integrity.py", "freeze", "--feature", "F001", path).returncode == 0
    toy.write(path, toy.read(path) + "\n# changed\n")
    again = run_script(toy.path, "integrity.py", "freeze", "--feature", "F001", path)
    assert again.returncode == 1 and "different hash" in again.stderr
    code, data = check(toy)
    assert code == 1 and data["modified"] == [path]
