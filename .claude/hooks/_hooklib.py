"""Shared helpers for the harness's Claude Code hooks.

Hook scripts live in .claude/hooks/ and import harness code from the repository they belong
to (two levels up). The data root they act on is CLAUDE_PROJECT_DIR (set by Claude Code),
falling back to the git top level of the working directory.

Protocol (Claude Code hooks reference): the hook reads one JSON object on stdin. Exit 0
allows, exit 2 blocks with stderr as the reason shown to Claude. Any other exit code would
be a non-blocking error, so every hook goes through `run()`, which turns unexpected errors
into a block (fail closed) for every role except an explicit owner.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

CODE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE_ROOT / "harness"))

import common  # noqa: E402

HOOK_LOG = "harness/logs/hooks.jsonl"


class Block(Exception):
    """Raised by a hook to block the action with a message for the agent."""

    def __init__(self, rule: str, message: str, target: str = "") -> None:
        super().__init__(message)
        self.rule = rule
        self.message = message
        self.target = target


def data_root() -> Path:
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return Path(env).resolve()
    return common.find_root()


def read_input() -> dict[str, Any]:
    raw = sys.stdin.read()
    data = json.loads(raw) if raw.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("hook input is not a JSON object")
    return data


def log(
    root: Path, hook: str, decision: str, rule: str = "", target: str = "", **extra: Any
) -> None:
    with contextlib.suppress(OSError):  # logging must never decide the outcome
        common.append_jsonl(
            root / HOOK_LOG,
            {
                "time": common.now_utc(),
                "hook": hook,
                "role": common.current_role() or "undeclared",
                "decision": decision,
                "rule": rule,
                "target": target,
                **extra,
            },
        )


def run(hook: str, handler: Callable[[Path, dict[str, Any]], None]) -> NoReturn:
    """Run `handler(root, input)`. Block on `Block`; fail closed on any other error."""
    root: Path | None = None
    try:
        root = data_root()
        handler(root, read_input())
    except Block as block:
        if root is not None:
            log(root, hook, "block", block.rule, block.target)
        print(f"BLOCKED by harness hook {hook} ({block.rule}): {block.message}", file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        if root is not None:
            log(root, hook, "error", "hook-error", "", error=detail)
        if common.current_role() == "owner":
            print(
                f"WARNING: harness hook {hook} failed ({detail}). Allowed because "
                "HARNESS_ROLE=owner; repair the hook.",
                file=sys.stderr,
            )
            sys.exit(0)
        print(
            f"BLOCKED by harness hook {hook}: the hook failed ({detail}), so the action is "
            "blocked (fail closed). Report this in harness/questions.md if it persists.",
            file=sys.stderr,
        )
        sys.exit(2)
    sys.exit(0)


def relative_to_root(root: Path, raw: str, cwd: str | None) -> tuple[str | None, Path]:
    """Resolve `raw` (absolute or relative to cwd), following symlinks.

    Returns (posix path relative to root or None if outside root, resolved absolute path).
    """
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(cwd or Path.cwd()) / path
    resolved = Path(os.path.realpath(path))
    try:
        return resolved.relative_to(Path(os.path.realpath(root))).as_posix(), resolved
    except ValueError:
        return None, resolved


TEMP_PREFIXES = (
    "/tmp/",  # noqa: S108 (prefix comparison only, nothing is created)
    "/private/tmp/",
    "/var/folders/",
    "/private/var/folders/",
)


def is_temp_path(path: Path) -> bool:
    text = str(path)
    tmpdir = os.path.realpath(os.environ.get("TMPDIR", "/tmp"))  # noqa: S108
    return text.startswith(TEMP_PREFIXES) or text.startswith(tmpdir.rstrip("/") + "/")


def frozen_paths(root: Path) -> set[str]:
    lock = root / common.load_config(root).lock_rel
    if not lock.exists():
        return set()
    return set(common.read_json(lock).get("frozen", {}))


def check_write(root: Path, raw: str, cwd: str | None) -> tuple[str | None, common.Decision | None]:
    """Apply the permission matrix to a direct write of `raw`. Raises Block when denied."""
    role = common.current_role()
    rel, resolved = relative_to_root(root, raw, cwd)
    if rel is None:
        if role == "owner" or is_temp_path(resolved):
            return None, None
        raise Block(
            "INV-015",
            f"{role or 'an undeclared session'} may not write outside the repository ({resolved}). "
            "Use a path inside the repository or the system temp directory.",
            str(resolved),
        )
    cfg = common.load_config(root)
    decision = common.decide(
        role,
        rel,
        branch=common.current_branch(root),
        frozen=rel in frozen_paths(root),
        exists=resolved.exists(),
        branch_prefix=cfg.branch_prefix,
    )
    if not decision.allowed:
        raise Block(decision.invariant, decision.reason, rel)
    return rel, decision
