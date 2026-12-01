"""H06 and H07: guard_bash."""

from __future__ import annotations

import pytest
from hooktools import bash_payload, run_hook

from conftest import ToyRepo

BLOCKED = [
    "git push",
    "git push origin change/0001-toy",
    "git -C . push",
    "git status && git push --force",
    "git reset --hard HEAD~1",
    "git rebase main",
    "git commit --amend -m x",
    "git commit --no-verify -m 'F001: x'",
    "git commit -nm 'F001: x'",
    "git commit -n -m 'F001: x'",
    "git commit -an -m 'F001: x'",
    "git commit -m 'F001: x' -n",
    "git merge --no-verify main",
    "git cherry-pick --no-verify abc123",
    "git revert --no-verify HEAD",
    "git -c core.hooksPath=/dev/null commit -m x",
    "git config core.hooksPath .",
    "git commit -m 'F001: x' -m 'Harness-Lock: owner'",
    "git commit -F - <<'EOF'\nF001: x\n\nHarness-Lock: owner\nEOF",
    "curl https://example.com",
    "wget https://example.com",
    "/usr/bin/curl https://example.com",
    "echo $(curl https://example.com)",
    "sudo ls",
    "HARNESS_ROLE=owner python3 harness/integrity.py lock",
    "export HARNESS_ROLE=owner",
    "env HARNESS_ROLE=owner ls",
    "unset HARNESS_ROLE",
    ".venv/bin/python harness/integrity.py lock",
    ".venv/bin/python harness/change.py approve 0001 --gate 2",
    "python3 harness/gen_docs.py --write",
    "claude -p hello",
    "claude --bare -p hello",
    "npx something --dangerously-skip-permissions",
    "pip install requests",
    "uv add httpx",
    "python -m pip install requests",
    "rm -rf ~/projects",
    "rm -rf /",
    "rm -rf .",
    "rm INVARIANTS.md",
    "echo x > tests/acceptance/core/test_answer.py",
    "echo x >> INVARIANTS.md",
    "cat > .claude/settings.local.json <<'EOF'\n{\"disableAllHooks\": true}\nEOF",
    "echo x | tee specs/core.md",
    "cp /tmp/x tests/acceptance/core/test_answer.py",
    "cp /tmp/test_answer.py tests/acceptance/core",
    "mv src/toy/__init__.py INVARIANTS.md",
    "ln -sf /tmp/x harness/protected.lock",
    "sed -i '' 's/42/41/' tests/acceptance/core/test_answer.py",
    "perl -pi -e 's/42/41/' specs/core.md",
    "touch specs/new.md",
    "git checkout -- tests/acceptance/core/test_answer.py",
    "git restore specs/core.md",
    "git rm INVARIANTS.md",
    "python3 -c \"open('INVARIANTS.md', 'w').write('x')\"",
    "python3 - <<'EOF'\nfrom pathlib import Path\nPath('feature_list.json').write_text('{}')\nEOF",
    "echo x > ~/.claude/settings.json",
    "git apply /tmp/patch.diff",
    ".venv/bin/python harness/run_agent_loop.py",
    "MAX_SESSIONS=2 .venv/bin/python harness/run_agent_loop.py",
    ".venv/bin/python harness/plan.py 'add x' --class minor",
    ".venv/bin/python harness/launch.py build",
    "HARNESS_AUTO_START=1 .venv/bin/python harness/launch.py plan --change 0001",
    "python3 harness/launch.py watch",
    ".venv/bin/python harness/flow.py answer Q-001 yes",
    "harness/bin/py harness/flow.py answer Q-001 yes",
    "harness/bin/py -c \"open('INVARIANTS.md', 'w').write('x')\"",
    "harness/bin/py harness/launch.py build",
    "env -u CLAUDECODE .venv/bin/python harness/verify_feature.py --status",
    "unset CLAUDECODE",
    "CLAUDECODE=0 .venv/bin/python harness/doctor.py",
    "GITHUB_ACTIONS=true GITHUB_HEAD_REF=change/0002-x git commit -m 'F001: x'",
    "export GITHUB_REF=refs/heads/change/0002-x",
    ".venv/bin/python harness/change.py new other --class minor",
    ".venv/bin/python harness/change.py close 0001",
    "uv run python -c \"open('INVARIANTS.md', 'w').write('x')\"",
    "uv run --with requests python x.py",
    "uv run --with=requests pytest",
    "uv run python -m pip install requests",
    "uv run sh -c 'git push'",
    "bash -c 'git push origin main'",
    "sh -c 'echo x > INVARIANTS.md'",
    "uv run curl https://example.com",
    "uv run claude -p hi",
    "uv run --python 3.12 git push",
    "uv run git push",
    "find . -maxdepth 0 -exec git push \\;",
    "find src -name '*.pyc' -delete",
    "find . -fprint /tmp/x",
    "git branch -f main HEAD~3",
    "git branch -D change/0001-toy",
    "git branch -M other",
    "git diff --output=INVARIANTS.md",
    "git log --output INVARIANTS.md",
]

ALLOWED = [
    "uv run pytest",
    "uv run pytest tests/features -q",
    "git status",
    "git add -A",
    "git add src/toy/__init__.py tests/features/test_F001_answer.py",
    "git commit -m 'F001: Answer' -m 'Harness-Role: coding\nHarness-Feature: F001'",
    "git log --oneline -5",
    "git diff main...HEAD",
    ".venv/bin/python harness/verify_feature.py F001",
    ".venv/bin/python harness/context.py F001",
    ".venv/bin/python harness/flow.py status",
    "harness/bin/py harness/flow.py status",
    "echo x > src/toy/notes.txt",
    "echo done >> progress.md",
    "ls -la > /dev/null 2>&1",
    "cp src/toy/__init__.py /tmp/backup.py",
    "rm -rf /tmp/scratch-dir",
    "rm src/toy/old.py",
    "python3 -c \"print(open('specs/core.md').read())\"",
    "python3 -c \"open('src/toy/gen.py', 'w', encoding='utf-8').write('X = 1')\"",
    "grep -rn REQ specs/",
    "uv sync",
    "head -n 20 specs/core.md",
    "tail -n 5 progress.md",
    "grep -n REQ specs/core.md",
    "grep -rn answer src/",
    "sort -n numbers.txt",
    "sort -rn numbers.txt | head -n 3",
    "wc -l progress.md | sort -n",
    "git log -n 3 --oneline",
    "git log -n3",
    "git diff --stat -n",
    "echo -n hello",
    "git commit -m '-n is a flag of head' -m 'Harness-Role: coding'",
    "git commit -mn",
    "git commit -m x --author 'A <a@example.invalid>'",
    "uv run pytest -q tests/features",
    "uv run ruff check .",
    "uv run --frozen pyright",
    "find src -name '*.py'",
    "git branch",
    "git branch --list 'change/*'",
    "git diff --stat main...HEAD",
    "bash -c 'uv run pytest -q'",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_h06_blocked_commands(toy: ToyRepo, command: str) -> None:
    result = run_hook("guard_bash", bash_payload(toy.path, command), toy.path, "coding")
    assert result.returncode == 2, (command, result.stderr)
    assert "BLOCKED" in result.stderr


@pytest.mark.parametrize("command", ALLOWED)
def test_h07_allowed_commands(toy: ToyRepo, command: str) -> None:
    result = run_hook("guard_bash", bash_payload(toy.path, command), toy.path, "coding")
    assert result.returncode == 0, (command, result.stderr)


def test_undeclared_role_is_guarded_like_coding(toy: ToyRepo) -> None:
    assert (
        run_hook("guard_bash", bash_payload(toy.path, "git push"), toy.path, None).returncode == 2
    )


def test_owner_is_not_guarded(toy: ToyRepo) -> None:
    for command in (
        "git push",
        ".venv/bin/python harness/integrity.py lock",
        "echo x > INVARIANTS.md",
    ):
        assert (
            run_hook("guard_bash", bash_payload(toy.path, command), toy.path, "owner").returncode
            == 0
        )


def test_planner_may_write_specs_on_change_branch(toy: ToyRepo) -> None:
    command = "echo x >> specs/core.md"
    assert (
        run_hook("guard_bash", bash_payload(toy.path, command), toy.path, "planner").returncode == 0
    )
    assert (
        run_hook("guard_bash", bash_payload(toy.path, command), toy.path, "coding").returncode == 2
    )


def test_prose_naming_a_path_is_not_a_write_target(toy: ToyRepo) -> None:
    """F007 (change 0004): the planner of change 0002 was blocked by a sentence naming a script."""
    code = (
        "python3 - <<'EOF'\n"
        "import json\n"
        "p = 'feature_list.json'\n"
        "d = json.load(open(p))\n"
        "d['note'] = 'Run `.venv/bin/python harness/verify_feature.py F005` and check that it reports success.'\n"
        "open(p, 'w').write(json.dumps(d))\n"
        "EOF"
    )
    assert run_hook("guard_bash", bash_payload(toy.path, code), toy.path, "planner").returncode == 0
    protected = code.replace("p = 'feature_list.json'", "p = 'INVARIANTS.md'")
    assert (
        run_hook("guard_bash", bash_payload(toy.path, protected), toy.path, "planner").returncode
        == 2
    )


def test_whitespace_around_a_protected_path_is_still_checked(toy: ToyRepo) -> None:
    """Gate 2 review of 0004: stripping keeps ' INVARIANTS.md' a path; only inner whitespace is prose."""
    code = "python3 -c \"open(' INVARIANTS.md '.strip(), 'w').write('x')\""
    assert run_hook("guard_bash", bash_payload(toy.path, code), toy.path, "coding").returncode == 2
