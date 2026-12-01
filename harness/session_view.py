"""Live view of a streamed agent session (change 0008).

Turns `claude -p --output-format stream-json` events into a live state (step, last action,
elapsed time, silence), prints a live line (updated in place on a terminal, one line per
action otherwise), warns once per silence period, and writes harness/state/loop-live.json
for `harness/status.py --watch`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

import common

LIVE_STATE = "harness/state/loop-live.json"

_STEPS: tuple[tuple[str, str], ...] = (
    (r"verify_feature\.py", "verifying"),
    (r"\bgit commit\b", "committing"),
    (r"\bpytest\b", "testing"),
    (r"\b(ruff|pyright|lint-imports|layers\.py|check_all\.py)\b", "checking"),
    (r"^\s*(cat|ls|head|tail|grep|find|wc|git (status|diff|log|show|branch))\b", "reading"),
)


def area_of(feature: dict[str, Any] | None) -> str:
    reqs = (feature or {}).get("reqs") or []
    match = re.match(r"REQ-([A-Z]+)-", str(reqs[0])) if reqs else None
    return match.group(1) if match else "-"


def describe(name: str, tool_input: dict[str, Any]) -> tuple[str, str]:
    """(step, action) for one tool use."""
    target = (
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("pattern")
        or tool_input.get("command")
        or ""
    )
    target = " ".join(str(target).split())[:60]
    action = f"{name} {target}".strip()
    if name in ("Read", "Grep", "Glob"):
        return "reading", action
    if name in ("Edit", "Write", "NotebookEdit"):
        return "editing", action
    if name == "Bash":
        command = str(tool_input.get("command", ""))
        for pattern, step in _STEPS:
            if re.search(pattern, command):
                return step, action
        return "running", action
    return "working", action


def write_live(root: Path, state: dict[str, Any]) -> None:
    path = root / LIVE_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def clear_live(root: Path) -> None:
    (root / LIVE_STATE).unlink(missing_ok=True)


def read_live(root: Path) -> dict[str, Any] | None:
    path = root / LIVE_STATE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def mmss(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}" if minutes < 100 else f"{minutes // 60}h{minutes % 60:02d}"


@dataclass
class LiveView:
    root: Path
    session: int
    role: str
    feature: str
    area: str
    change: str
    silence_warn_s: int = 300
    out: TextIO = field(default_factory=lambda: sys.stdout)
    tty: bool | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    step: str = "starting"
    last_action: str = ""
    started: float = field(default_factory=time.monotonic)
    last_event: float = field(default_factory=time.monotonic)
    warned: bool = False
    _written: float = 0.0

    def __post_init__(self) -> None:
        if self.tty is None:
            self.tty = bool(getattr(self.out, "isatty", lambda: False)())
        self.started_at = common.now_utc()
        self._save(force=True)

    def line(self) -> str:
        elapsed = mmss(time.monotonic() - self.started)
        return f"[s{self.session} {self.feature} {self.area} | {self.step} | {elapsed} | {self.last_action}]"

    def on_event(self, event: dict[str, Any]) -> None:
        self.last_event = time.monotonic()
        self.warned = False
        actions: list[tuple[str, str]] = []
        if event.get("type") == "assistant":
            content = (event.get("message") or {}).get("content") or []
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    raw_input = block.get("input")
                    tool_input: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}
                    actions.append(describe(str(block.get("name", "?")), tool_input))
                elif block.get("type") == "text" and not actions:
                    self.step = "thinking"
        for step, action in actions:
            self.step, self.last_action = step, action
            self._print(new_action=True)
        if not actions:
            self._print(new_action=False)
        self._save()

    def tick(self) -> None:
        """Called about once a second while the session runs."""
        quiet = time.monotonic() - self.last_event
        if not self.warned and quiet >= self.silence_warn_s:
            self.warned = True
            self._finish_line()
            last = self.last_action or "none"
            print(
                f"    warning: no agent activity for {int(quiet // 60)} min (last: {last})",
                file=self.out,
                flush=True,
            )
        if self.tty:
            self._print(new_action=False)
        self._save()

    def close(self) -> None:
        self._finish_line()

    def _print(self, new_action: bool) -> None:
        if self.tty:
            print("\r\033[K" + self.line()[:160], end="", file=self.out, flush=True)
        elif new_action:
            print("    " + self.line(), file=self.out, flush=True)

    def _finish_line(self) -> None:
        if self.tty:
            print(file=self.out, flush=True)

    def _save(self, force: bool = False) -> None:
        nowm = time.monotonic()
        if not force and nowm - self._written < 1.0:
            return
        self._written = nowm
        write_live(
            self.root,
            {
                "pid": os.getpid(),
                "change": self.change,
                "session": self.session,
                "role": self.role,
                "feature": self.feature,
                "area": self.area,
                "step": self.step,
                "started": self.started_at,
                "elapsed_s": int(nowm - self.started),
                "quiet_s": int(nowm - self.last_event),
                "last_action": self.last_action,
                "updated": common.now_utc(),
                "waiting_until": None,
                "summary": self.summary,
            },
        )
