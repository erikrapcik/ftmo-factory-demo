"""PreToolUse hook for file edit tools (Edit, Write, NotebookEdit).

Applies the permission matrix in harness/common.py to the target path for the current role
(HARNESS_ROLE) and branch, and blocks with exit 2 and a message that names the invariant and
what to do instead. Extra checks: writes outside the repository (except temp dirs), the
planner's edits of feature_list.json must not change volatile fields, and ADRs added by a
planner must have status proposed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import Block, common

PATH_FIELDS = ("file_path", "notebook_path", "path")
PLANNER_STATUS_MOVES = {("idea", "todo"), ("idea", "dropped"), ("todo", "dropped")}
FIXED_FIELDS = ("passes", "verified_at", "verified_commit", "blocked_by")


def new_text(root: Path, rel: str, tool: str, tool_input: dict[str, Any]) -> str | None:
    if tool == "Write":
        return str(tool_input.get("content", ""))
    path = root / rel
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    if tool == "Edit":
        old, new = str(tool_input.get("old_string", "")), str(tool_input.get("new_string", ""))
        if old not in current:
            return None  # the edit will fail on its own
        return (
            current.replace(old, new)
            if tool_input.get("replace_all")
            else current.replace(old, new, 1)
        )
    return None


def check_volatile(root: Path, rel: str, tool: str, tool_input: dict[str, Any]) -> None:
    text = new_text(root, rel, tool, tool_input)
    if text is None:
        if tool not in ("Write", "Edit"):
            raise Block("INV-002", f"{tool} on {rel} cannot be checked; use Edit or Write.", rel)
        return
    try:
        after = common.features_by_id(json.loads(text))
    except (json.JSONDecodeError, AttributeError, TypeError, KeyError):
        return  # invalid JSON is caught by schema validation, not by this guard
    path = root / rel
    before = common.features_by_id(common.read_json(path)) if path.exists() else {}
    problems: list[str] = []
    for fid, old in before.items():
        if fid not in after and old.get("status") == "done":
            problems.append(f"{fid} is done and cannot be removed")
    for fid, new in after.items():
        old = before.get(fid)
        if old is None:
            if new.get("passes") or new.get("verified_at") or new.get("verified_commit"):
                problems.append(f"new feature {fid} must not be marked verified")
            if new.get("status") not in ("idea", "todo"):
                problems.append(f"new feature {fid} must start as idea or todo")
            continue
        for key in FIXED_FIELDS:
            if new.get(key) != old.get(key):
                problems.append(f"{fid}.{key} is written only by harness scripts")
        if (
            new.get("status") != old.get("status")
            and (old.get("status"), new.get("status")) not in PLANNER_STATUS_MOVES
        ):
            problems.append(
                f"{fid} status {old.get('status')} -> {new.get('status')} is not a planner move"
            )
    if problems:
        raise Block(
            "INV-002",
            "; ".join(problems)
            + ". Verification fields change only through harness/verify_feature.py.",
            rel,
        )


def handler(root: Path, data: dict[str, Any]) -> None:
    tool = str(data.get("tool_name", ""))
    tool_input = data.get("tool_input") or {}
    raw = next((tool_input[k] for k in PATH_FIELDS if isinstance(tool_input.get(k), str)), None)
    if not raw:
        if common.current_role() == "owner":
            return
        raise Block(
            "INV-015", f"cannot determine the target path of {tool}; blocked (fail closed)."
        )
    rel, decision = _hooklib.check_write(root, raw, data.get("cwd"))
    if rel is None or decision is None:
        return
    if decision.perm.no_volatile:
        check_volatile(root, rel, tool, tool_input)
    if (
        decision.perm.new_only
        and tool == "Write"
        and "- Status: proposed" not in str(tool_input.get("content", ""))
    ):
        raise Block(
            "INV-016", f"a new ADR by this role must have '- Status: proposed' ({rel}).", rel
        )


if __name__ == "__main__":
    _hooklib.run("guard_edit", handler)
