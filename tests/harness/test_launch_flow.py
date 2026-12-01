"""Harness 2.1.0: the owner's decision starts the next step (launch.py), and flow.py derives the
one next command for the developer from the change's state."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

import pytest

from conftest import ROOT, ToyRepo, feature, run_script

PROPOSAL_PATH = "changes/0001-toy/proposal.md"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FakeOsascript:
    """Stands in for osascript: records each call's script and the markers it inherited."""

    def __init__(self, tmp: Path, exit_code: int = 0) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        self.log = tmp / "osascript.jsonl"
        self.bin = tmp / "osascript"
        self.bin.write_text(
            "#!/bin/sh\n"
            f'"{sys.executable}" - "$@" <<\'EOF\'\n'
            "import json, os, sys\n"
            f"with open({str(self.log)!r}, 'a') as h:\n"
            "    h.write(json.dumps({'argv': sys.argv[1:], 'env': {k: os.environ.get(k) for k in"
            " ('CLAUDECODE', 'CLAUDE_CODE_CHILD_SESSION')}}) + '\\n')\n"
            "EOF\n"
            f"exit {exit_code}\n",
            encoding="utf-8",
        )
        self.bin.chmod(0o755)

    @property
    def env(self) -> dict[str, str]:
        return {
            "HARNESS_AUTO_START": "1",
            "HARNESS_LAUNCH_PLATFORM": "darwin",
            "HARNESS_OSASCRIPT": str(self.bin),
            # The suite pretends to run inside Claude Code: the new window must not see it.
            "CLAUDECODE": "1",
            "CLAUDE_CODE_CHILD_SESSION": "1",
        }

    def calls(self) -> list[dict[str, object]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def lines(self) -> list[str]:
        """The shell line of each `do script`."""
        out = []
        for call in self.calls():
            argv = call["argv"]
            assert isinstance(argv, list) and argv[0] == "-e"
            match = re.search(r'do script "(.*)"\n', argv[1], re.S)
            assert match, argv[1]
            out.append(match.group(1).replace('\\"', '"').replace("\\\\", "\\"))
        return out


def owner(repo: ToyRepo, script: str, *args: str, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    return run_script(repo.path, script, *args, role="owner", env=env)


def set_front(repo: ToyRepo, path: str = PROPOSAL_PATH, **fields: str) -> None:
    text = repo.read(path)
    for key, value in fields.items():
        text = re.sub(rf"(?m)^{key}: .*$", f"{key}: {value}", text)
    repo.write(path, text)


def ready_for_gate_2(repo: ToyRepo) -> None:
    """The toy change before gate 2: ready, no gate 2 in the record, committed and locked."""
    set_front(repo, status="ready-for-gate-2", gate2_approved_at="null")
    repo.set_approval("0001-toy", gate2=None)
    repo.lock()
    repo.commit("0001: ready for gate 2")


def new_major(repo: ToyRepo, *extra: str, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    repo.git("switch", "-q", "main")
    return owner(repo, "change.py", "new", "big-thing", "--class", "major", *extra, env=env)


def window_parts(line: str) -> list[str]:
    assert " && " in line
    return shlex.split(line.split(" && ", 1)[1])


# ---------------------------------------------------------------------------
# launch.py and the triggers
# ---------------------------------------------------------------------------


def test_gate_2_approval_starts_the_loop_and_a_status_window(toy: ToyRepo, tmp_path: Path) -> None:
    ready_for_gate_2(toy)
    fake = FakeOsascript(tmp_path / "osa")
    result = owner(toy, "change.py", "approve", "0001", "--gate", "2", env=fake.env)
    assert result.returncode == 0, result.stdout + result.stderr
    loop, watch = fake.lines()
    assert loop.startswith(f"cd {shlex.quote(str(toy.path))} && ")
    parts = window_parts(loop)
    assert parts[parts.index("HARNESS_ROLE=owner") + 1 :][:2] == ["caffeinate", "-i"]
    assert parts[-1] == "harness/run_agent_loop.py"
    for marker in ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION"):
        assert ["-u", marker] in [parts[i : i + 2] for i in range(len(parts))]
    watch_parts = window_parts(watch)
    assert "HARNESS_ROLE=reviewer" in watch_parts and "caffeinate" not in watch_parts
    assert watch_parts[-2:] == ["harness/status.py", "--watch"]
    # osascript itself runs without the Claude Code markers (the window gets none either).
    assert all(
        c["env"] == {"CLAUDECODE": None, "CLAUDE_CODE_CHILD_SESSION": None} for c in fake.calls()
    )
    assert "gate 2 approved" in result.stdout and "Started [build]" in result.stdout


def test_gate_1_approval_starts_the_planner(toy: ToyRepo, tmp_path: Path) -> None:
    assert new_major(toy, "--no-start").returncode == 0
    fake = FakeOsascript(tmp_path / "osa")
    result = owner(toy, "change.py", "approve", "0002", "--gate", "1", env=fake.env)
    assert result.returncode == 0, result.stdout + result.stderr
    (line,) = fake.lines()
    parts = window_parts(line)
    role = parts.index("HARNESS_ROLE=owner")
    assert parts[role + 1 : role + 3] == ["caffeinate", "-i"]
    assert parts[role + 4] == "harness/plan.py" and parts[-2:] == ["--change", "0002"]


def test_new_with_a_brief_starts_the_planner_and_keeps_the_brief(
    toy: ToyRepo, tmp_path: Path
) -> None:
    fake = FakeOsascript(tmp_path / "osa")
    brief = tmp_path / "brief.md"
    brief.write_text("Make the toy greet.\n", encoding="utf-8")
    result = new_major(toy, "--brief", str(brief), env=fake.env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Make the toy greet." in toy.read("changes/0002-big-thing/brief.md")
    assert toy.git("status", "--porcelain") == ""
    (line,) = fake.lines()
    assert "harness/plan.py" in line and "changes/0002-big-thing/brief.md" in line


def test_new_with_text_brief_and_without_brief(toy: ToyRepo, tmp_path: Path) -> None:
    fake = FakeOsascript(tmp_path / "osa")
    assert new_major(toy, env=fake.env).returncode == 0
    assert fake.calls() == [] and not (toy.path / "changes/0002-big-thing/brief.md").exists()
    toy.git("switch", "-q", "main")
    result = owner(
        toy,
        "change.py",
        "new",
        "small",
        "--class",
        "minor",
        "--brief",
        "Greet politely",
        env=fake.env,
    )
    assert result.returncode == 0, result.stderr
    assert "Greet politely" in toy.read("changes/0003-small/brief.md")
    assert len(fake.calls()) == 1


def test_no_start_flag_only_prints_the_command(toy: ToyRepo, tmp_path: Path) -> None:
    ready_for_gate_2(toy)
    fake = FakeOsascript(tmp_path / "osa")
    result = owner(toy, "change.py", "approve", "0001", "--gate", "2", "--no-start", env=fake.env)
    assert result.returncode == 0, result.stderr
    assert fake.calls() == []
    assert "Not started (--no-start)" in result.stdout
    assert "HARNESS_ROLE=owner caffeinate -i" in result.stdout
    assert "harness/run_agent_loop.py" in result.stdout


def test_auto_start_false_only_prints_the_command(toy: ToyRepo, tmp_path: Path) -> None:
    toy.write(
        "pyproject.toml",
        toy.read("pyproject.toml").replace(
            'package = "toy"', 'package = "toy"\nauto_start = false'
        ),
    )
    fake = FakeOsascript(tmp_path / "osa")
    result = owner(toy, "launch.py", "build", env=fake.env)
    assert result.returncode == 0, result.stderr
    assert fake.calls() == []
    assert "Not started ([tool.harness] auto_start = false)" in result.stdout
    assert "harness/run_agent_loop.py" in result.stdout


def test_outside_macos_only_prints_the_command(toy: ToyRepo, tmp_path: Path) -> None:
    fake = FakeOsascript(tmp_path / "osa")
    result = owner(toy, "launch.py", "build", env={**fake.env, "HARNESS_LAUNCH_PLATFORM": "linux"})
    assert result.returncode == 0, result.stderr
    assert fake.calls() == []
    assert "Not started (not macOS (linux))" in result.stdout
    assert "[build] cd " in result.stdout and "[watch] cd " in result.stdout


def test_failing_osascript_falls_back_to_printing(toy: ToyRepo, tmp_path: Path) -> None:
    fake = FakeOsascript(tmp_path / "osa", exit_code=1)
    result = owner(toy, "launch.py", "watch", env=fake.env)
    assert result.returncode == 0, result.stderr
    assert "Not started (osascript failed" in result.stdout
    assert "harness/status.py --watch" in result.stdout


def test_missing_osascript_falls_back_to_printing(toy: ToyRepo, tmp_path: Path) -> None:
    env = {
        **FakeOsascript(tmp_path / "osa").env,
        "HARNESS_OSASCRIPT": str(tmp_path / "missing"),
    }
    result = owner(toy, "launch.py", "watch", env=env)
    assert "Not started (osascript not found)" in result.stdout


def test_tests_never_start_windows_by_default(toy: ToyRepo) -> None:
    result = owner(toy, "launch.py", "watch")
    assert "Not started (HARNESS_AUTO_START=0)" in result.stdout


@pytest.mark.parametrize("role", ["coding", "planner", "initializer", "reviewer", None])
def test_launch_is_owner_only(toy: ToyRepo, tmp_path: Path, role: str | None) -> None:
    fake = FakeOsascript(tmp_path / "osa")
    result = run_script(toy.path, "launch.py", "build", role=role, env=fake.env)
    assert result.returncode == 2 and "owner only" in result.stderr
    assert fake.calls() == []


def test_build_refuses_without_gate_2(toy: ToyRepo, tmp_path: Path) -> None:
    ready_for_gate_2(toy)
    result = owner(toy, "launch.py", "build", env=FakeOsascript(tmp_path / "osa").env)
    assert result.returncode == 2 and "no gate 2" in result.stderr


def test_launch_and_answer_ask_the_owner_first() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    ask = settings["permissions"]["ask"]
    assert "Bash(*launch.py*)" in ask and "Bash(*flow.py answer*)" in ask
    allow = " ".join(settings["permissions"]["allow"])
    assert "launch.py" not in allow and "flow.py answer" not in allow


# ---------------------------------------------------------------------------
# flow.py: the Next line for every state
# ---------------------------------------------------------------------------


def next_line(repo: ToyRepo, role: str | None = "owner") -> str:
    result = run_script(repo.path, "flow.py", "status", role=role)
    assert result.returncode == 0, result.stdout + result.stderr
    last = result.stdout.strip().splitlines()[-1]
    assert last.startswith("Next: "), result.stdout
    return last


def major_draft(repo: ToyRepo) -> None:
    assert new_major(repo, "--no-start").returncode == 0


def write_proposal_why(repo: ToyRepo, change_id: str) -> None:
    path = f"changes/{change_id}/proposal.md"
    repo.write(
        path,
        re.sub(r"(?m)^## Why\n", "## Why\n\nThe toy must do more.\n", repo.read(path)),
    )


def add_question(repo: ToyRepo, status: str = "open") -> None:
    repo.write(
        "harness/questions.md",
        repo.read("harness/questions.md")
        + "\n## Q-001: Which greeting?\n- Status: "
        + status
        + "\n- Asked: 2026-12-01 by coding, feature F001, change 0001-toy\n"
        "- Question: hello or hi?\n- Options considered:\n  1. hello\n  2. hi\n- Owner answer:\n",
    )


def planner_log(repo: ToyRepo, change_id: str, **fields: object) -> None:
    record = {
        "change": change_id,
        "role": "planner",
        "end": "2026-12-01T10:00:00+00:00",
        **fields,
    }
    path = repo.path / "harness/logs/sessions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def state_main_without_change(repo: ToyRepo) -> None:
    repo.git("switch", "-q", "main")
    repo.git("branch", "-D", "change/0001-toy")


def state_main_with_open_change(repo: ToyRepo) -> None:
    repo.git("switch", "-q", "main")


def state_major_empty(repo: ToyRepo) -> None:
    major_draft(repo)


def state_major_written(repo: ToyRepo) -> None:
    major_draft(repo)
    write_proposal_why(repo, "0002-big-thing")


def state_major_planned(repo: ToyRepo) -> None:
    major_draft(repo)
    planner_log(repo, "0002-big-thing")


def state_minor_draft(repo: ToyRepo) -> None:
    repo.git("switch", "-q", "main")
    assert owner(repo, "change.py", "new", "small", "--class", "minor").returncode == 0


def state_proposal_approved(repo: ToyRepo) -> None:
    major_draft(repo)
    assert owner(repo, "change.py", "approve", "0002", "--gate", "1").returncode == 0


def state_planner_unfinished(repo: ToyRepo) -> None:
    state_proposal_approved(repo)
    planner_log(repo, "0002-big-thing", unfinished=True, unfinished_reason="turn limit reached")


def state_ready(repo: ToyRepo) -> None:
    ready_for_gate_2(repo)


def state_building(repo: ToyRepo) -> None:
    pass  # the toy change: gate 2 approved, F001 todo


def state_all_done(repo: ToyRepo) -> None:
    repo.set_features(feature(status="done", passes=True))


def state_blocked(repo: ToyRepo) -> None:
    add_question(repo, status="answered")
    repo.set_features(feature(status="blocked", blocked_by="Q-001"))


def state_open_question(repo: ToyRepo) -> None:
    add_question(repo)


def state_running(repo: ToyRepo) -> None:
    repo.write(
        "harness/state/loop-live.json",
        json.dumps({"pid": os.getpid(), "role": "coding", "session": 1}),
    )


def state_implemented(repo: ToyRepo) -> None:
    set_front(repo, status="implemented")
    repo.set_approval("0001-toy", implemented="2026-12-01T10:00:00+00:00")


def state_merged(repo: ToyRepo) -> None:
    state_implemented(repo)
    set_front(repo, status="merged")
    repo.set_approval("0001-toy", final="merged")


NEXT = [
    (
        state_main_without_change,
        "Next: /h:new <slug> <request in plain words, or a path to a brief>",
    ),
    (state_main_with_open_change, "Next: git switch change/0001-toy"),
    (state_major_empty, "Next: /h:plan"),
    (state_major_planned, "Next: /h:proposal"),
    (state_major_written, "Next: /h:proposal"),
    (state_minor_draft, "Next: /h:plan"),
    (state_proposal_approved, "Next: /h:plan"),
    (state_planner_unfinished, "Next: /h:plan"),
    (state_ready, "Next: /h:spec"),
    (state_building, "Next: /h:build"),
    (state_running, "Next: /h:status"),
    (state_open_question, "Next: /h:questions"),
    (state_blocked, "Next: /h:questions"),
    (state_all_done, "Next: /h:close"),
    (state_implemented, "Next: /h:merged"),
    (state_merged, "Next: git switch main"),
]


@pytest.mark.parametrize(("setup", "expected"), NEXT, ids=[s.__name__[6:] for s, _ in NEXT])
def test_status_ends_with_the_next_command(toy: ToyRepo, setup, expected: str) -> None:  # type: ignore[no-untyped-def]
    setup(toy)
    assert next_line(toy) == expected
    assert next_line(toy) == expected  # deterministic: the same state gives the same line


def test_approve_shows_the_gate_and_the_exact_command(toy: ToyRepo) -> None:
    ready_for_gate_2(toy)
    result = run_script(toy.path, "flow.py", "approve", role="owner")
    assert "Approve gate 2 of 0001-toy" in result.stdout
    assert result.stdout.strip().splitlines()[-1] == (
        "Run: .venv/bin/python harness/change.py approve 0001 --gate 2"
    )


def test_approve_for_gate_1_and_when_nothing_is_due(toy: ToyRepo) -> None:
    result = run_script(toy.path, "flow.py", "approve", role="owner")
    assert "Nothing to approve" in result.stdout and "Run:" not in result.stdout
    major_draft(toy)
    result = run_script(toy.path, "flow.py", "approve", role="owner")
    assert "Run: .venv/bin/python harness/change.py approve 0002 --gate 1" in result.stdout


def test_approve_tells_a_non_owner_session_how_to_start(toy: ToyRepo) -> None:
    ready_for_gate_2(toy)
    result = run_script(toy.path, "flow.py", "approve", role=None)
    assert "HARNESS_ROLE=owner claude" in result.stdout


def test_build_and_plan_print_the_launch_command_only_when_due(toy: ToyRepo) -> None:
    build = run_script(toy.path, "flow.py", "build", role="owner").stdout
    assert build.strip().splitlines()[-1] == "Run: .venv/bin/python harness/launch.py build"
    plan = run_script(toy.path, "flow.py", "plan", role="owner").stdout
    assert "Run:" not in plan and plan.strip().endswith("Next: /h:build")


def test_proposal_pack_lists_files_checklist_and_questions(toy: ToyRepo) -> None:
    major_draft(toy)
    out = run_script(toy.path, "flow.py", "proposal", role="owner").stdout
    assert "changes/0002-big-thing/proposal.md" in out and "changes/0002-big-thing/design.md" in out
    assert "- [ ] Why:" in out
    assert out.strip().endswith("Next: /h:approve")


def test_spec_pack_lists_requirements_tests_review_validate(toy: ToyRepo) -> None:
    ready_for_gate_2(toy)
    out = run_script(toy.path, "flow.py", "spec", role="owner").stdout
    assert "REQ-CORE-001 ADDED" in out
    assert "tests/acceptance/core/test_answer.py::test_plain_answer  [REQ-CORE-001]" in out
    assert "validate 0001-toy: ok" in out
    assert "- [ ] Acceptance tests:" in out
    assert out.strip().endswith("Next: /h:approve")


def test_answer_records_unblocks_and_commits(toy: ToyRepo) -> None:
    add_question(toy)
    toy.set_features(feature(status="blocked", blocked_by="Q-001"))
    toy.commit("Q-001")
    result = run_script(toy.path, "flow.py", "answer", "Q-001", "hello,", "always", role="owner")
    assert result.returncode == 0, result.stderr
    text = toy.read("harness/questions.md")
    assert "- Status: answered" in text and "- Owner answer: hello, always (" in text
    assert toy.git("status", "--porcelain") == ""
    assert "answer Q-001" in toy.git("log", "-1", "--format=%s")
    assert toy.feature("F001")["status"] == "todo" and toy.feature("F001")["blocked_by"] is None
    assert result.stdout.strip().endswith("Next: /h:build")
    again = run_script(toy.path, "flow.py", "answer", "Q-001", "x", role="owner")
    assert again.returncode == 2 and "not open" in again.stderr


def test_answer_is_owner_only(toy: ToyRepo) -> None:
    add_question(toy)
    toy.commit("Q-001")
    result = run_script(toy.path, "flow.py", "answer", "Q-001", "x", role="coding")
    assert result.returncode == 2 and "owner only" in result.stderr


# ---------------------------------------------------------------------------
# Commands and the developer guide
# ---------------------------------------------------------------------------

COMMANDS = ROOT / ".claude/commands/h"


def command_names() -> set[str]:
    return {p.stem for p in COMMANDS.glob("*.md")}


def test_every_command_in_the_developer_guide_exists() -> None:
    guide = (ROOT / "docs/developer-guide.md").read_text(encoding="utf-8")
    used = set(re.findall(r"/h:([a-z-]+)", guide))
    assert used, "the guide names no /h: command"
    assert used <= command_names(), sorted(used - command_names())


def test_every_next_command_exists() -> None:
    source = (ROOT / "harness/flow.py").read_text(encoding="utf-8")
    used = set(re.findall(r'"/h:([a-z-]+)', source))
    assert used <= command_names(), sorted(used - command_names())
    for name in (
        "new",
        "proposal",
        "spec",
        "approve",
        "questions",
        "answer",
        "build",
        "close",
        "merged",
        "status",
        "help",
        "plan",
    ):
        assert name in command_names(), name


def test_commands_run_only_existing_scripts() -> None:
    for path in COMMANDS.glob("*.md"):
        for command in re.findall(r"!`([^`]+)`", path.read_text(encoding="utf-8")):
            for script in re.findall(r"harness/[\w/]+\.py", command):
                assert (ROOT / script).exists(), f"{path.name}: {script}"
            assert "change.py approve" not in command and "launch.py" not in command, (
                f"{path.name} must not run an owner decision during expansion"
            )


def test_gate_checklists_have_both_gates() -> None:
    text = (ROOT / "changes/_templates/gate-checklists.md").read_text(encoding="utf-8")
    assert "## Gate 1" in text and "## Gate 2" in text
