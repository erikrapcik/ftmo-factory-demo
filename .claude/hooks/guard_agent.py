"""PreToolUse hook for subagents (Agent, Task): agent roles run subagents in the foreground.

Harness 1.4.0. An unattended session (`claude -p`) ends when the model's last turn ends. A
subagent started in the background may still be running then: its review is lost and the
planner reports a gate as prepared that was never reviewed. Agent roles must therefore wait
for every subagent. The owner may use background subagents interactively.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import Block, common


def handler(root: Path, data: dict[str, Any]) -> None:
    del root
    if common.current_role() == "owner":
        return
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return
    if tool_input.get("run_in_background") is True:
        tool = str(data.get("tool_name", "Agent"))
        raise Block(
            "subagent-foreground",
            f"{tool} with run_in_background is not allowed for agent roles: the session can "
            "end before a background subagent finishes and its result would be lost. Run the "
            "subagent in the foreground (omit run_in_background) and wait for its result.",
            tool,
        )


if __name__ == "__main__":
    _hooklib.run("guard_agent", handler)
