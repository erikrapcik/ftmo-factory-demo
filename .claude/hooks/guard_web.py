"""PreToolUse hook for web tools (WebFetch, WebSearch): owner only (owner decision D5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import Block, common


def handler(root: Path, data: dict[str, Any]) -> None:
    del root
    if common.current_role() == "owner":
        return
    tool = str(data.get("tool_name", "web tool"))
    raise Block(
        "web-owner-only",
        f"{tool} is available to the owner role only. Work from the repository; if you need "
        "outside information, write a question in harness/questions.md.",
        tool,
    )


if __name__ == "__main__":
    _hooklib.run("guard_web", handler)
