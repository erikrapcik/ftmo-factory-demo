"""Harness 2.2.0: the /h: commands work before the project is set up.

A project copied without --trust has no git repository and no .venv; one whose owner skipped
./init.sh has no .venv. The /h: commands run the harness scripts through harness/bin/py
(.venv/bin/python, else another Python 3.12+), and flow.py then names the setup step instead
of failing: `Next: ./init.sh --bootstrap` without a repository or a first commit,
`Next: ./init.sh` without .venv.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from envtools import clean_env

from conftest import ROOT

COMMANDS = ROOT / ".claude/commands/h"
VIEWS = (
    "status",
    "next",
    "proposal",
    "spec",
    "approve",
    "build",
    "plan",
    "questions",
    "pr",
    "merged",
)


def make_project(tmp: Path, *, repo: bool, commit: bool) -> Path:
    """A project folder with the harness scripts and a pyproject, but no .venv."""
    root = tmp / "project"
    shutil.copytree(
        ROOT / "harness",
        root / "harness",
        ignore=shutil.ignore_patterns("__pycache__", "logs", "state"),
    )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "toy"\nversion = "0.0.0"\n\n[tool.harness]\npackage = "toy"\n',
        encoding="utf-8",
    )
    if repo:
        git(root, "init", "-q", "-b", "main")
    if commit:
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "Initial import")
    return root


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        cwd=root, check=True, capture_output=True, env=env_for(root),
    )  # fmt: skip


def env_for(root: Path, path: str | None = None) -> dict[str, str]:
    env = clean_env(GIT_CEILING_DIRECTORIES=str(root.parent))
    if path is not None:
        env["PATH"] = path
    return env


def python_only_path(tmp: Path) -> str:
    """PATH whose only Python is the one running the tests (3.12+), as `python3`."""
    bin_dir = tmp / "pybin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    (bin_dir / "dirname").symlink_to(shutil.which("dirname") or "/usr/bin/dirname")
    (bin_dir / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
    return str(bin_dir)


def no_python_path(tmp: Path) -> str:
    """PATH without any Python and without uv: only what the launcher itself needs."""
    bin_dir = tmp / "nopy"
    bin_dir.mkdir()
    (bin_dir / "dirname").symlink_to(shutil.which("dirname") or "/usr/bin/dirname")
    return str(bin_dir)


def launch(root: Path, path: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(root / "harness/bin/py"), *args],
        cwd=root,
        env=env_for(root, path),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def last_line(text: str) -> str:
    return text.strip().splitlines()[-1]


# ---------------------------------------------------------------------------
# flow.py through the launcher, without .venv
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("repo", "commit", "expected"),
    [
        (False, False, "Next: ./init.sh --bootstrap"),
        (True, False, "Next: ./init.sh --bootstrap"),
        (True, True, "Next: ./init.sh"),
    ],
    ids=["no-git", "no-commit", "no-venv"],
)
def test_status_names_the_setup_step(
    tmp_path: Path, repo: bool, commit: bool, expected: str
) -> None:
    root = make_project(tmp_path, repo=repo, commit=commit)
    result = launch(root, python_only_path(tmp_path), "harness/flow.py", "status")
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert last_line(result.stdout) == expected
    assert "Why: " in result.stdout


def test_missing_venv_is_explained(tmp_path: Path) -> None:
    root = make_project(tmp_path, repo=True, commit=True)
    out = launch(root, python_only_path(tmp_path), "harness/flow.py", "status").stdout
    assert ".venv/bin/python is missing" in out
    assert "./init.sh installs Python through uv" in out


@pytest.mark.parametrize("view", VIEWS)
def test_every_view_names_the_setup_step_outside_git(tmp_path: Path, view: str) -> None:
    root = make_project(tmp_path, repo=False, commit=False)
    result = launch(root, python_only_path(tmp_path), "harness/flow.py", view)
    assert result.returncode == 0, result.stderr
    assert last_line(result.stdout) == "Next: ./init.sh --bootstrap"


def test_answer_refuses_before_setup(tmp_path: Path) -> None:
    root = make_project(tmp_path, repo=True, commit=True)
    result = launch(root, python_only_path(tmp_path), "harness/flow.py", "answer", "Q-001", "yes")
    assert result.returncode == 2
    assert "Next: ./init.sh" in result.stderr


# ---------------------------------------------------------------------------
# The launcher itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("repo", "expected"),
    [(True, "Next: ./init.sh"), (False, "Next: ./init.sh --bootstrap")],
    ids=["git", "no-git"],
)
def test_launcher_without_any_python_still_names_the_next_step(
    tmp_path: Path, repo: bool, expected: str
) -> None:
    root = make_project(tmp_path, repo=repo, commit=repo)
    result = launch(root, no_python_path(tmp_path), "harness/flow.py", "status")
    assert result.returncode == 0
    assert "no Python 3.12 or newer was found" in result.stdout
    assert last_line(result.stdout) == expected


def test_launcher_without_any_python_refuses_a_decision(tmp_path: Path) -> None:
    root = make_project(tmp_path, repo=True, commit=True)
    result = launch(root, no_python_path(tmp_path), "harness/flow.py", "answer", "Q-001", "x")
    assert result.returncode == 2


def test_launcher_prefers_the_project_venv(tmp_path: Path) -> None:
    root = make_project(tmp_path, repo=True, commit=True)
    fake = root / ".venv/bin/python"
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\necho "venv python $*"\n', encoding="utf-8")
    fake.chmod(0o755)
    result = launch(root, python_only_path(tmp_path), "harness/flow.py", "status")
    assert result.stdout.strip() == "venv python harness/flow.py status"


def test_launcher_skips_a_python_older_than_3_12(tmp_path: Path) -> None:
    root = make_project(tmp_path, repo=True, commit=True)
    bin_dir = tmp_path / "oldpy"
    bin_dir.mkdir()
    old = bin_dir / "python3"
    old.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")  # fails the version check
    old.chmod(0o755)
    (bin_dir / "dirname").symlink_to(shutil.which("dirname") or "/usr/bin/dirname")
    result = launch(root, str(bin_dir), "harness/flow.py", "status")
    assert "no Python 3.12 or newer was found" in result.stdout


# ---------------------------------------------------------------------------
# The /h: commands use the launcher
# ---------------------------------------------------------------------------


def test_commands_run_harness_scripts_through_the_launcher() -> None:
    for path in sorted(COMMANDS.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("!`") or line.startswith("allowed-tools:"):
                assert ".venv/bin/python" not in line, f"{path.name}: {line}"
        for match in re.findall(r"!`([^`]*)`", text):
            if "harness/" in match and ".py" in match:
                assert match.startswith("harness/bin/py harness/"), f"{path.name}: {match}"


def test_settings_allow_every_flow_view_through_the_launcher() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    allow = settings["permissions"]["allow"]
    for view in VIEWS:
        if view == "approve":
            continue  # approve has its own rule set: it may print a decision
        assert f"Bash(harness/bin/py harness/flow.py {view} *)" in allow, view
    assert not any("flow.py answer" in rule for rule in allow)


def test_launcher_is_executable() -> None:
    assert os.access(ROOT / "harness/bin/py", os.X_OK)
