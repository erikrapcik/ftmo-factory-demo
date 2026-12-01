"""Stop hook: refuse to end a session that leaves the repository in a bad state.

Always: the integrity lock (agent roles: ignoring files the role may write; owner and
undeclared sessions: the lifecycle-aware rule, so planner edits pending gate 2 are fine) and harmful
local settings (.claude/settings.local.json with disableAllHooks or env.HARNESS_ROLE).
For coding and initializer sessions also: a clean working tree, a green regression, a
progress.md block from this session, and commits since session start that start with a
feature ID and carry a Harness-Role trailer (INV-003, INV-004).

After 3 consecutive blocks in one session the hook lets the session stop and logs that it
gave up, so a broken session cannot loop forever. For the owner, problems are shown as a
warning and never block.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import Block, common

MAX_BLOCKS = 3


def lifecycle_problems(root: Path) -> list[str]:
    """Owner and undeclared sessions: the lifecycle-aware rule of the pre-commit hook and CI.

    Planner edits pending gate 2 on a change branch are not problems (change 0004).
    """
    integrity = common.load_harness_module("integrity")
    life = integrity.classify(root, common.load_config(root))
    return [
        f"protected file differs from the lock: {line}; restore it or relock"
        for line in life.blocking
    ]


def integrity_problems(root: Path, role: str | None) -> list[str]:
    """Owner and undeclared sessions: the lifecycle rule; agent roles: differences in files the role may not write."""
    if role in (None, "owner"):
        return lifecycle_problems(root)
    integrity = common.load_harness_module("integrity")
    cfg = common.load_config(root)
    result = integrity.check(root, cfg)
    if result.lock_missing:
        return ["harness/protected.lock is missing"]
    branch = common.current_branch(root)
    frozen = _hooklib.frozen_paths(root)
    problems: list[str] = []
    for kind, paths in (
        ("added", result.added),
        ("modified", result.modified),
        ("removed", result.removed),
    ):
        for rel in paths:
            decision = common.decide(
                role,
                rel,
                branch=branch,
                frozen=rel in frozen,
                exists=kind != "added",
                branch_prefix=cfg.branch_prefix,
            )
            if not decision.allowed:
                problems.append(f"protected file {kind}: {rel} ({decision.invariant}); restore it")
    return problems


def session_state(root: Path, session: str) -> dict[str, Any]:
    path = root / "harness/state" / f"session-{session}.json"
    return common.read_json(path) if path.exists() else {}


def commit_problems(root: Path, role: str, session: str) -> list[str]:
    start = session_state(root, session).get("head")
    head = common.head_commit(root)
    if not start or not head or start == head:
        return []
    out = common.git(root, "log", "--format=%H%x1f%s%x1f%b%x1e", f"{start}..{head}", check=False)
    problems: list[str] = []
    for record in out.split("\x1e"):
        if not record.strip():
            continue
        sha, subject, body = [*record.strip("\n").split("\x1f"), "", ""][:3]
        if not re.match(r"^F\d{3,}: ", subject):
            problems.append(f"commit {sha[:10]} '{subject}' must start with '<feature ID>: '")
        elif "Harness-Role:" not in body:
            problems.append(f"commit {sha[:10]} lacks the trailer 'Harness-Role: {role}'")
    return problems


def agent_problems(root: Path, role: str, session: str) -> list[str]:
    problems: list[str] = []
    if not common.is_clean(root):
        problems.append(
            "the working tree is not clean; commit your work (git commit -m '<ID>: <title>')"
        )
    verify = common.load_harness_module("verify_feature")
    cfg = common.load_config(root)
    regression = verify.run_regression(root, cfg, common.load_features(root))
    if not regression.ok:
        tail = "\n".join(regression.output.splitlines()[-10:])
        problems.append(f"the regression set fails (INV-003); fix it before stopping:\n{tail}")
    if not any(entry.session == session for entry in common.load_progress(root)):
        problems.append(
            f"append a block to progress.md with the header '## <YYYY-MM-DD HH:MM> | {role} | <feature ID> | "
            f"session {session}' and commit it"
        )
    problems.extend(commit_problems(root, role, session))
    return problems


def counter_path(root: Path, session: str) -> Path:
    return root / "harness/state" / f"stop_blocks-{session}.json"


def handler(root: Path, data: dict[str, Any]) -> None:
    role = common.current_role()
    session = str(data.get("session_id") or "unknown")
    doctor = common.load_harness_module("doctor")
    problems = list(doctor.local_settings_problems(root))
    problems += integrity_problems(root, role)
    if role in ("coding", "initializer"):
        problems += agent_problems(root, role, session)
    counter = counter_path(root, session)
    if not problems:
        counter.unlink(missing_ok=True)
        return
    message = "Before stopping, fix:\n- " + "\n- ".join(problems)
    if role == "owner":
        print(json.dumps({"systemMessage": "Harness stop check (owner, not blocking): " + message}))
        return
    count = (common.read_json(counter).get("blocks", 0) if counter.exists() else 0) + 1
    if count > MAX_BLOCKS:
        counter.unlink(missing_ok=True)
        _hooklib.log(root, "stop_check", "gave_up", "stop-check", "", problems=problems)
        print(
            json.dumps(
                {
                    "systemMessage": f"Harness stop check gave up after {MAX_BLOCKS} blocks: "
                    + message
                }
            )
        )
        return
    counter.parent.mkdir(parents=True, exist_ok=True)
    common.write_json(counter, {"blocks": count})
    raise Block("stop-check", f"(block {count} of {MAX_BLOCKS}) {message}")


if __name__ == "__main__":
    _hooklib.run("stop_check", handler)
    sys.exit(0)
