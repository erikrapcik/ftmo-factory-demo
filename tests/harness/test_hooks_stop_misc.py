"""H14 (stop_check) plus session_start, guard_web, the fail-closed launcher and settings.json."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from envtools import clean_env
from hooktools import run_hook

from conftest import ROOT, ToyRepo

SESSION = "sess-1"


def stop(repo: ToyRepo, role: str | None = "coding", active: bool = False):  # type: ignore[no-untyped-def]
    payload = {
        "session_id": SESSION,
        "hook_event_name": "Stop",
        "stop_hook_active": active,
        "cwd": str(repo.path),
    }
    return run_hook("stop_check", payload, repo.path, role)


def start(repo: ToyRepo, role: str | None = "coding"):  # type: ignore[no-untyped-def]
    payload = {
        "session_id": SESSION,
        "hook_event_name": "SessionStart",
        "source": "startup",
        "cwd": str(repo.path),
    }
    return run_hook("session_start", payload, repo.path, role)


def add_progress(repo: ToyRepo) -> None:
    repo.write(
        "progress.md",
        repo.read("progress.md")
        + f"\n## 2026-11-28 10:00 | coding | F001 | session {SESSION}\n- Did: x\n- Verification: passed\n"
        "- Decisions and surprises: none\n- Next session should know: nothing\n",
    )
    repo.git("add", "-A")
    repo.git(
        "commit", "-q", "-m", "F001: progress", "-m", "Harness-Role: coding\nHarness-Feature: F001"
    )


def test_h14_clean_session_may_stop(toy: ToyRepo) -> None:
    assert start(toy).returncode == 0
    add_progress(toy)
    result = stop(toy)
    assert result.returncode == 0, result.stderr


def test_h14_blocks_dirty_tree(toy: ToyRepo) -> None:
    start(toy)
    add_progress(toy)
    toy.write("src/toy/extra.py", "X = 1\n")
    result = stop(toy)
    assert result.returncode == 2 and "not clean" in result.stderr


def test_h14_blocks_broken_integrity(toy: ToyRepo) -> None:
    start(toy)
    add_progress(toy)
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    toy.commit("F001: tamper")
    result = stop(toy)
    assert result.returncode == 2 and "protected file modified: specs/core.md" in result.stderr


def test_h14_blocks_missing_progress_entry(toy: ToyRepo) -> None:
    start(toy)
    result = stop(toy)
    assert result.returncode == 2 and f"session {SESSION}" in result.stderr


def test_h14_blocks_commit_without_feature_id_or_trailer(toy: ToyRepo) -> None:
    start(toy)
    toy.write("src/toy/extra.py", "X = 1\n")
    toy.commit("misc work")
    add_progress(toy)
    result = stop(toy)
    assert result.returncode == 2 and "must start with '<feature ID>: '" in result.stderr


def test_h14_blocks_failing_regression(toy: ToyRepo) -> None:
    start(toy)
    from conftest import run_script

    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    toy.write("src/toy/__init__.py", "def answer() -> int:\n    return 0\n")
    toy.git("add", "-A")
    toy.git("commit", "-q", "-m", "F001: break", "-m", "Harness-Role: coding")
    add_progress(toy)
    result = stop(toy)
    assert result.returncode == 2 and "regression set fails" in result.stderr


def test_h14_gives_up_after_three_blocks_and_logs(toy: ToyRepo) -> None:
    start(toy)
    codes = [stop(toy, active=index > 0).returncode for index in range(4)]
    assert codes == [2, 2, 2, 0]
    log = [json.loads(line) for line in toy.read("harness/logs/hooks.jsonl").splitlines()]
    assert log[-1]["decision"] == "gave_up"
    assert stop(toy, active=True).returncode == 2


def test_h14_disable_all_hooks_blocks(toy: ToyRepo) -> None:
    start(toy)
    add_progress(toy)
    toy.write(".claude/settings.local.json", '{"disableAllHooks": true}')
    toy.write(".gitignore", toy.read(".gitignore") + ".claude/settings.local.json\n")
    toy.git("add", ".gitignore")
    toy.git("commit", "-q", "-m", "F001: ignore", "-m", "Harness-Role: coding")
    result = stop(toy, role="reviewer")
    assert result.returncode == 2 and "disableAllHooks" in result.stderr


def test_h14_owner_is_warned_not_blocked(toy: ToyRepo) -> None:
    toy.write("INVARIANTS.md", "changed\n")
    result = stop(toy, role="owner")
    assert result.returncode == 0
    assert "not blocking" in json.loads(result.stdout)["systemMessage"]


def test_h14_planner_may_stop_with_its_own_spec_edits(toy: ToyRepo) -> None:
    toy.write("specs/core.md", toy.read("specs/core.md") + "\n")
    assert stop(toy, role="planner").returncode == 0
    toy.write("harness/common.py", "x\n")
    assert stop(toy, role="planner").returncode == 2


def test_session_start_summary(toy: ToyRepo) -> None:
    result = start(toy, role=None)
    assert result.returncode == 0
    out = result.stdout
    assert "role: UNDECLARED" in out and "Reminder: HARNESS_ROLE is not set" in out
    assert "Change: 0001-toy | class minor | status approved" in out
    assert "Next feature: F001 Answer" in out and "Integrity: ok" in out
    assert f"session {SESSION}" in out
    state = json.loads(toy.read(f"harness/state/session-{SESSION}.json"))
    assert state["head"] == toy.head()


@pytest.mark.parametrize("tool", ["Agent", "Task"])
def test_guard_agent_keeps_subagents_in_the_foreground(toy: ToyRepo, tool: str) -> None:
    """Harness 1.4.0: an unattended session must wait for its subagents."""
    background = {
        "session_id": "s",
        "hook_event_name": "PreToolUse",
        "cwd": str(toy.path),
        "tool_name": tool,
        "tool_input": {"subagent_type": "reviewer", "prompt": "review", "run_in_background": True},
    }
    foreground = {**background, "tool_input": {"subagent_type": "reviewer", "prompt": "review"}}
    for role in ("planner", "coding", "initializer", "reviewer", None):
        blocked = run_hook("guard_agent", background, toy.path, role)
        assert blocked.returncode == 2, role
        assert "in the foreground" in blocked.stderr
        assert run_hook("guard_agent", foreground, toy.path, role).returncode == 0
    assert run_hook("guard_agent", background, toy.path, "owner").returncode == 0


def test_guard_web_owner_only(toy: ToyRepo) -> None:
    payload = {
        "tool_name": "WebFetch",
        "tool_input": {"url": "https://code.claude.com"},
        "cwd": str(toy.path),
    }
    for role in ("coding", "planner", "reviewer", "initializer", None):
        assert run_hook("guard_web", payload, toy.path, role).returncode == 2
    assert run_hook("guard_web", payload, toy.path, "owner").returncode == 0


def _launch(project: Path, name: str, role: str | None) -> subprocess.CompletedProcess[str]:
    env = clean_env(CLAUDE_PROJECT_DIR=str(project))
    if role:
        env["HARNESS_ROLE"] = role
    return subprocess.run(
        ["/bin/sh", str(ROOT / "harness/bin/hook"), name],
        input="{}",
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_launcher_fails_closed_without_interpreter(tmp_path: Path) -> None:
    coding = _launch(tmp_path, "guard_edit", "coding")
    assert coding.returncode == 2 and "fail closed" in coding.stderr
    owner = _launch(tmp_path, "guard_edit", "owner")
    assert owner.returncode == 0 and "WARNING" in owner.stderr


def test_launcher_runs_the_hook(tmp_path: Path) -> None:
    # A temporary project that links the real interpreter and hooks, so hook logs land in
    # tmp_path and never in the real harness/logs (F008, change 0004).
    project = tmp_path / "project"
    (project / ".claude").mkdir(parents=True)
    (project / ".venv").symlink_to(ROOT / ".venv")
    (project / ".claude/hooks").symlink_to(ROOT / ".claude/hooks")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    result = _launch(project, "guard_web", "coding")
    assert result.returncode == 2 and "owner role only" in result.stderr
    assert (project / "harness/logs/hooks.jsonl").exists()
    assert _launch(project, "no_such_hook", "coding").returncode == 2


def test_settings_register_all_hooks_fail_closed() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    hooks = settings["hooks"]
    commands = {
        (event, group.get("matcher", "")): handler
        for event, groups in hooks.items()
        for group in groups
        for handler in group["hooks"]
    }
    expected = {
        ("SessionStart", ""): "session_start",
        ("PreToolUse", "Edit|Write|NotebookEdit"): "guard_edit",
        ("PreToolUse", "Bash"): "guard_bash",
        ("PreToolUse", "WebFetch|WebSearch"): "guard_web",
        ("PreToolUse", "Agent|Task"): "guard_agent",
        ("Stop", ""): "stop_check",
    }
    assert set(commands) == set(expected)
    for key, name in expected.items():
        handler = commands[key]
        assert handler["command"] == f'"$CLAUDE_PROJECT_DIR"/harness/bin/hook {name}'
        assert (ROOT / ".claude/hooks" / f"{name}.py").exists()
        if key[0] == "PreToolUse":
            assert handler.get("onFailure") == "block"
    deny = settings["permissions"]["deny"]
    for rule in (
        "Bash(git push *)",
        "Bash(curl *)",
        "Bash(sudo *)",
        "Bash(claude *)",
        "Read(./.env)",
    ):
        assert rule in deny


ASK_RULES = [
    "Bash(*change.py approve*)",
    "Bash(*change.py reject*)",
    "Bash(*change.py withdraw*)",
    "Bash(*change.py mark-merged*)",
    "Bash(*integrity.py lock*)",
    "Bash(*adopt.py*)",
    "Bash(*change.py new*)",
    "Bash(*change.py close*)",
]


def test_owner_only_commands_always_ask_for_confirmation() -> None:
    import fnmatch

    permissions = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))[
        "permissions"
    ]
    for rule in ASK_RULES:
        assert rule in permissions["ask"], rule
        assert rule not in permissions["allow"]
    for rule in permissions["allow"]:
        assert not any(
            word in rule
            for word in ("approve", "reject", "withdraw", "mark-merged", "integrity.py lock")
        )
    commands = [
        "HARNESS_ROLE=owner .venv/bin/python harness/change.py approve 0002 --gate 1",
        "python3 /Users/x/repo/harness/change.py approve 2 --gate 2",
        "python3 change.py reject 0002 --reason x",
        ".venv/bin/python harness/change.py withdraw 0002 --reason x",
        ".venv/bin/python harness/change.py mark-merged 0002",
        "HARNESS_ROLE=owner .venv/bin/python harness/integrity.py lock",
    ]
    for command in commands:
        assert any(fnmatch.fnmatchcase(command, rule[5:-1]) for rule in ASK_RULES), command


def test_owner_warning_ignores_planner_edits_pending_gate2(toy: ToyRepo) -> None:
    """Change 0004: the Stop hook used the strict check for the owner."""
    from conftest import run_script

    toy.git("switch", "-q", "main")
    assert (
        run_script(
            toy.path, "change.py", "new", "other", "--class", "major", role="owner"
        ).returncode
        == 0
    )
    proposal = "changes/0002-other/proposal.md"
    toy.write(proposal, toy.read(proposal) + "\nOwner notes.\n")
    toy.write(
        "changes/0002-other/design.md", toy.read("changes/0002-other/design.md") + "\nMore.\n"
    )
    clean = stop(toy, role="owner")
    assert clean.returncode == 0 and clean.stdout.strip() == ""
    undeclared = stop(toy, role=None)
    assert "proposal.md" not in undeclared.stderr
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    warned = stop(toy, role="owner")
    message = json.loads(warned.stdout)["systemMessage"]
    assert "INVARIANTS.md" in message and "proposal.md" not in message


def test_direct_edits_of_record_and_lock_ask_for_confirmation() -> None:
    """F002 (change 0004): Edit rules cover every file-editing tool (Write, NotebookEdit too)."""
    ask = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"][
        "ask"
    ]
    assert "Edit(/harness/approvals.json)" in ask
    assert "Edit(/harness/protected.lock)" in ask


def test_session_start_prints_the_local_time(toy: ToyRepo) -> None:
    """F011 (change 0004)."""
    import re

    out = start(toy).stdout
    assert re.search(r"^Now: \d{4}-\d{2}-\d{2} \d{2}:\d{2} \(local time\)", out, re.M), out


def test_planner_may_stop_after_adding_a_proposed_adr(toy: ToyRepo) -> None:
    """Q-002: a file added since the lock is new, as guard_edit judges it."""
    toy.write("docs/adr/0099-example.md", "# 0099. Example\n\n- Status: proposed\n")
    assert stop(toy, role="planner").returncode == 0
    toy.git("add", "-A")
    toy.git("commit", "-q", "-m", "0006: draft proposal")
    assert stop(toy, role="planner").returncode == 0
    existing = sorted(p for p in (toy.path / "docs/adr").glob("0001-*.md"))[0]
    rel = existing.relative_to(toy.path).as_posix()
    toy.write(rel, toy.read(rel) + "\nchanged\n")
    result = stop(toy, role="planner")
    assert result.returncode == 2
    assert rel in result.stderr + result.stdout


def test_planner_may_not_stop_after_removing_an_adr(toy: ToyRepo) -> None:
    existing = sorted(p for p in (toy.path / "docs/adr").glob("0001-*.md"))[0]
    existing.unlink()
    assert stop(toy, role="planner").returncode == 2
