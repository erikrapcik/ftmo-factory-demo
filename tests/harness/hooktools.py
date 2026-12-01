"""Helpers to run the real hook scripts against a toy repository with JSON on stdin."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from envtools import clean_env

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".claude/hooks"


def run_hook(
    name: str,
    payload: dict[str, Any] | str,
    root: Path,
    role: str | None,
    *,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = clean_env(CLAUDE_PROJECT_DIR=str(root))
    if role:
        env["HARNESS_ROLE"] = role
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(HOOKS / f"{name}.py")],
        input=stdin,
        cwd=cwd or root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def edit_payload(root: Path, rel: str, tool: str = "Write", **tool_input: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"file_path": str(root / rel)}
    if tool == "Write":
        data.setdefault("content", "x\n")
    data.update(tool_input)
    return {
        "session_id": "test-session",
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_name": tool,
        "tool_input": data,
    }


def bash_payload(root: Path, command: str) -> dict[str, Any]:
    return {
        "session_id": "test-session",
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }
