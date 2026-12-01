"""adopt.py: the owner's step after `copier copy` or `copier update` (harness 1.3.0)."""

from __future__ import annotations

import json
import subprocess

from conftest import ToyRepo, run_script

ANSWERS = "# Changes here will be overwritten by Copier\n_commit: {version}\n_src_path: gh:org/tpl\nproject_name: Toy\n"


def with_answers(toy: ToyRepo, version: str = "v1.3.0") -> ToyRepo:
    toy.write(".copier-answers.yml", ANSWERS.format(version=version))
    toy.write("harness/VERSION", version.lstrip("v") + "\n")
    return toy


def adopt(toy: ToyRepo, *args: str, role: str | None = "owner") -> subprocess.CompletedProcess[str]:
    return run_script(toy.path, "adopt.py", "--yes", *args, role=role)


def test_adopt_is_owner_only(toy: ToyRepo) -> None:
    with_answers(toy)
    result = adopt(toy, role="coding")
    assert result.returncode == 2
    assert "owner only" in result.stderr


def test_adopt_locks_records_version_and_commits_with_trailers(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write("harness/extra.md", "new harness file from the template\n")
    result = adopt(toy)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "+ harness/extra.md" in result.stdout
    lock = json.loads(toy.read("harness/protected.lock"))
    assert lock["template"] == "v1.3.0"
    assert "harness/extra.md" in lock["files"]
    message = toy.git("log", "-1", "--format=%B")
    assert "Harness-Lock: owner" in message
    assert "Harness-Template: v1.3.0" in message
    assert toy.git("status", "--porcelain") == ""
    check = run_script(toy.path, "integrity.py", "check")
    assert check.returncode == 0, check.stdout


def test_adopt_refuses_conflict_markers(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write(
        "harness/extra.md", "<<<<<<< before updating\nold\n=======\nnew\n>>>>>>> after updating\n"
    )
    result = adopt(toy)
    assert result.returncode == 1
    assert "harness/extra.md: merge conflict markers" in result.stdout
    assert "template" not in json.loads(toy.read("harness/protected.lock"))


def test_adopt_refuses_rejected_hunks(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write("CLAUDE.md.rej", "@@ -1 +1 @@\n")
    result = adopt(toy)
    assert result.returncode == 1
    assert "rejected hunk" in result.stdout


def test_adopt_refuses_changed_project_state(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write("specs/core.md", toy.read("specs/core.md") + "\nextra\n")
    toy.write("specs/README.md", toy.read("specs/README.md") + "\ntemplate-owned\n")
    result = adopt(toy)
    assert result.returncode == 1
    assert "specs/core.md: project state differs" in result.stdout
    assert "specs/README.md: project state" not in result.stdout


def test_adopt_warns_on_untagged_template_version(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write(".copier-answers.yml", ANSWERS.format(version="v1.3.0-4-gabc1234"))
    result = adopt(toy, "--no-commit")
    assert result.returncode == 0, result.stdout
    assert "untagged template commit" in result.stdout
    assert json.loads(toy.read("harness/protected.lock"))["template"] == "v1.3.0-4-gabc1234"


def test_adopt_needs_the_answers_file(toy: ToyRepo) -> None:
    result = adopt(toy)
    assert result.returncode == 2
    assert ".copier-answers.yml is missing" in result.stderr


def test_doctor_warns_until_adopted(toy: ToyRepo) -> None:
    with_answers(toy)
    toy.write("harness/extra.md", "x\n")
    before = run_script(toy.path, "doctor.py", "--json")
    lock_check = next(c for c in json.loads(before.stdout) if c["check"] == "integrity lock")
    assert lock_check["status"] == "WARN"
    assert "not adopted yet" in lock_check["detail"]
    assert adopt(toy).returncode == 0
    after = run_script(toy.path, "doctor.py", "--json")
    lock_check = next(c for c in json.loads(after.stdout) if c["check"] == "integrity lock")
    assert lock_check["status"] == "OK"
