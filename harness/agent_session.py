"""Shared plumbing for unattended agent sessions (`claude -p`), used by run_agent_loop.py and plan.py.

- Refuses to start inside a Claude Code session: Claude Code sets CLAUDECODE=1 in every
  subprocess it spawns (Bash tool, hooks, status line, MCP servers; IDE terminals with the
  Claude extension set it too) and CLAUDE_CODE_CHILD_SESSION=1 for tool and hook
  subprocesses. Loops are started only by the owner from a plain terminal.
- Locates the claude binary: HARNESS_CLAUDE_BIN, then PATH, then ~/.local/bin/claude.
- Builds the command line: print mode, streamed JSON output (`stream-json --verbose`, change
  0008), the role prompt, model, max turns,
  `--setting-sources project` (local and user settings cannot change agent behavior),
  `--permission-mode dontAsk` with an explicit tool allowlist, and no web tools.
- Reads the stream line by line: every line goes to harness/logs/sessions/<session_id>.jsonl,
  every event to an optional live view; the last `result` event is the session result.
- Recognizes a usage limit of the subscription in a failed session (waiting.classify_limit)
  and appends one record per session to harness/logs/sessions.jsonl.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import common
import waiting

SESSIONS_LOG = "harness/logs/sessions.jsonl"
STREAM_DIR = "harness/logs/sessions"
CLAUDE_SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION")

READ_TOOLS = ("Read", "Glob", "Grep")
EDIT_TOOLS = ("Edit", "Write")

# Shell commands each role may run in an unattended session (--permission-mode dontAsk denies
# everything else). The role prompts list the same forms in their "Shell commands" section;
# tests/harness/test_shell_access.py keeps prompts and this table in sync (change 0003).
_READ_COMMANDS = (
    "Bash(ls *)",
    "Bash(cat *)",
    "Bash(head *)",
    "Bash(tail *)",
    "Bash(wc *)",
    "Bash(grep *)",
    "Bash(find *)",
)
_GIT_READ = (
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git log *)",
    "Bash(git show *)",
    "Bash(git branch *)",
)
_GIT_WRITE = ("Bash(git add *)", "Bash(git commit *)")
# `uv run` only for the project tools; `uv run *` would run any program (gate 2 review of 0003).
_HARNESS = (
    "Bash(uv run pytest *)",
    "Bash(uv run ruff *)",
    "Bash(uv run pyright *)",
    "Bash(uv run lint-imports *)",
    "Bash(.venv/bin/python harness/*)",
)
PRODUCT_CLI = "Bash(uv run <package> *)"  # <package> is [tool.harness] package (change 0004)
SHELL_COMMANDS: dict[str, tuple[str, ...]] = {
    "initializer": (
        "Bash(./init.sh *)",
        PRODUCT_CLI,
        *_HARNESS,
        *_GIT_READ,
        *_GIT_WRITE,
        "Bash(mkdir *)",
        *_READ_COMMANDS,
    ),
    "coding": (
        "Bash(./init.sh *)",
        PRODUCT_CLI,
        *_HARNESS,
        *_GIT_READ,
        *_GIT_WRITE,
        "Bash(mkdir *)",
        *_READ_COMMANDS,
    ),
    "planner": (*_HARNESS, *_GIT_READ, *_GIT_WRITE, "Bash(mkdir *)", *_READ_COMMANDS),
    "reviewer": ("Bash(.venv/bin/python harness/*)", *_GIT_READ, *_READ_COMMANDS),
}
DISALLOWED = ("WebFetch", "WebSearch")


def inside_claude_code(env: dict[str, str] | None = None) -> str | None:
    """Name of the environment variable showing we run inside Claude Code, or None."""
    source = os.environ if env is None else env
    for name in CLAUDE_SESSION_MARKERS:
        if source.get(name, "").strip() not in ("", "0"):
            return name
    return None


def refuse_inside_claude_code(script: str) -> None:
    marker = inside_claude_code()
    if marker:
        raise common.UsageError(
            f"{script} must be started by the owner from a plain terminal, not inside a Claude Code "
            f"session ({marker} is set). Open a terminal outside Claude Code (not an IDE terminal "
            "with the Claude extension) and run it there."
        )


def resolve_claude() -> str | None:
    explicit = os.environ.get("HARNESS_CLAUDE_BIN")
    if explicit:
        return explicit if Path(explicit).exists() else None
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local/bin/claude"
    return str(fallback) if fallback.exists() else None


UNSAFE_PACKAGE_NAMES = {
    "python",
    "python3",
    "pip",
    "pip3",
    "uv",
    "sh",
    "bash",
    "zsh",
    "env",
    "git",
    "claude",
    "pytest",
}


def shell_commands(role: str, package: str) -> list[str]:
    """The role's allowlist with the product package filled in.

    The product CLI rule is left out (fail closed) when the package name is empty, not a plain
    identifier, or the name of an interpreter or tool (it would allow arbitrary programs).
    """
    safe = (
        bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", package))
        and package.lower() not in UNSAFE_PACKAGE_NAMES
    )
    return [
        rule.replace("<package>", package)
        for rule in SHELL_COMMANDS[role]
        if rule != PRODUCT_CLI or safe
    ]


def allowed_tools(role: str, package: str) -> list[str]:
    tools = [*READ_TOOLS, *shell_commands(role, package)]
    if role != "reviewer":
        tools += list(EDIT_TOOLS)
    if role == "planner":
        tools.append("Agent(reviewer)")
    return tools


@dataclass
class SessionResult:
    session_id: str
    exit_code: int
    ok: bool
    result_text: str = ""
    turns: int | None = None
    cost_usd: float | None = None
    subtype: str | None = None
    is_error: bool | None = None
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    usage_limit: waiting.Limit | None = None
    error_text: str | None = None
    model: str | None = None


def build_command(
    claude: str,
    role: str,
    prompt: str,
    model: str,
    max_turns: int,
    session_id: str,
    package: str,
) -> list[str]:
    return [
        claude,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        model,
        "--max-turns",
        str(max_turns),
        "--session-id",
        session_id,
        "--setting-sources",
        "project",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--allowedTools",
        *allowed_tools(role, package),
        "--disallowedTools",
        *DISALLOWED,
    ]


def parse_output(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise ValueError("empty output")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = json.loads(text.splitlines()[-1])
    if isinstance(data, list):  # some versions emit a list of messages; take the result message
        data = next(
            (m for m in reversed(data) if isinstance(m, dict) and m.get("type") == "result"), {}
        )
    if not isinstance(data, dict):
        raise ValueError("output is not a JSON object")
    return data


class EventSink(Protocol):
    """What the session runner reports to: a live view (session_view.LiveView)."""

    def on_event(self, event: dict[str, Any]) -> None: ...

    def tick(self) -> None: ...


def _reader(stream: Any, sink: queue.Queue[tuple[str, str | None]], name: str) -> None:
    for line in iter(stream.readline, ""):
        sink.put((name, line))
    sink.put((name, None))


def _stream(
    cmd: list[str],
    root: Path,
    env: dict[str, str],
    timeout_s: int,
    log_path: Path,
    view: EventSink | None,
    tick_s: float,
) -> tuple[int, list[dict[str, Any]], str, str, bool]:
    """Run cmd, streaming stdout; (exit code, events, raw stdout, stderr, timed out)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        cmd,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        start_new_session=True,  # a timeout kills the whole process group (tool children too)
    )
    lines: queue.Queue[tuple[str, str | None]] = queue.Queue()
    readers = [
        threading.Thread(target=_reader, args=(proc.stdout, lines, "out"), daemon=True),
        threading.Thread(target=_reader, args=(proc.stderr, lines, "err"), daemon=True),
    ]
    for reader in readers:
        reader.start()
    events: list[dict[str, Any]] = []
    raw: list[str] = []
    err: list[str] = []
    open_streams = 2
    deadline = time.monotonic() + timeout_s
    exited_at: float | None = None
    timed_out = False
    with log_path.open("a", encoding="utf-8") as log:
        while open_streams:
            if time.monotonic() > deadline:
                timed_out = True
                _kill_group(proc)
                break
            if exited_at is None and proc.poll() is not None:
                exited_at = time.monotonic()
            if exited_at is not None and time.monotonic() - exited_at > 5:
                break  # claude exited; a grandchild keeps the pipe open
            try:
                name, line = lines.get(timeout=tick_s)
            except queue.Empty:
                if view:
                    view.tick()
                continue
            if line is None:
                open_streams -= 1
                continue
            if name == "err":
                err.append(line)
                continue
            raw.append(line)
            text = line.strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except json.JSONDecodeError:
                log.write(json.dumps({"received": common.now_utc(), "raw": text}) + "\n")
                continue
            log.write(json.dumps({"received": common.now_utc(), "event": event}) + "\n")
            log.flush()
            if isinstance(event, dict):
                events.append(event)
                if view:
                    view.on_event(event)
    try:
        code = proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        code = proc.wait()
    return code, events, "".join(raw), "".join(err)[-20000:], timed_out


def _kill_group(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()


def _last_assistant_text(events: list[dict[str, Any]]) -> str:
    """Text of the last assistant message the CLI synthesized itself (API errors), never text
    the agent wrote: agent text must not be able to trigger the usage-limit path."""
    for event in reversed(events):
        if event.get("type") != "assistant":
            continue
        message = event.get("message") or {}
        if message.get("model") != "<synthetic>" and not event.get("error"):
            continue
        content = message.get("content") or []
        texts = [
            str(b.get("text", ""))
            for b in (content if isinstance(content, list) else [])
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        if texts:
            return "\n".join(texts)
    return ""


def run(
    root: Path,
    cfg: common.Config,
    role: str,
    prompt: str,
    *,
    max_turns: int,
    timeout_s: int,
    view: EventSink | None = None,
    on_start: Callable[[str], None] | None = None,
    tick_s: float = 1.0,
) -> SessionResult:
    claude = resolve_claude()
    if claude is None:
        raise common.UsageError("claude not found (HARNESS_CLAUDE_BIN, PATH, ~/.local/bin/claude)")
    model = os.environ.get(f"HARNESS_MODEL_{role.upper()}") or str(
        cfg.get("models").get(role, "sonnet")
    )
    session_id = str(uuid.uuid4())
    if on_start:
        on_start(session_id)
    env = {k: v for k, v in os.environ.items() if k not in CLAUDE_SESSION_MARKERS}
    env["HARNESS_ROLE"] = role
    cmd = build_command(claude, role, prompt, model, max_turns, session_id, str(cfg.get("package")))
    code, events, stdout, stderr, timed_out = _stream(
        cmd, root, env, timeout_s, root / STREAM_DIR / f"{session_id}.jsonl", view, tick_s
    )
    if timed_out:
        return SessionResult(
            session_id, -1, False, error=f"timed out after {timeout_s} s", model=model
        )
    result = SessionResult(session_id, code, code == 0, model=model)
    data = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if data is None and any("type" in e for e in events):
        result.ok = False
        result.error = (
            f"unparseable output: no result event in the stream; stderr: {stderr.strip()[-500:]}"
        )
    elif data is None:
        try:
            data = parse_output(stdout)
        except (ValueError, json.JSONDecodeError) as exc:
            data = None
            result.ok = False
            result.error = f"unparseable output ({exc}); stderr: {stderr.strip()[-500:]}"
    if data is not None:
        result.raw = data
        result.session_id = str(data.get("session_id") or session_id)
        result.result_text = str(data.get("result") or "")
        turns = data.get("num_turns")
        result.turns = int(turns) if isinstance(turns, int | float) else None
        cost = data.get("total_cost_usd")
        result.cost_usd = float(cost) if isinstance(cost, int | float) else None
        result.subtype = str(data["subtype"]) if "subtype" in data else None
        result.is_error = bool(data["is_error"]) if "is_error" in data else None
        if result.is_error:
            result.ok = False
    if not result.ok:
        errors = (data or {}).get("errors") or []
        texts = [
            result.result_text,
            "\n".join(str(e) for e in errors) if isinstance(errors, list) else str(errors),
            _last_assistant_text(events),
            stderr[-2000:],
            "" if events else stdout[-2000:],
        ]
        result.usage_limit = waiting.classify_limit(texts)
        result.error_text = " | ".join(t.strip() for t in texts if t and t.strip())[:1000] or None
    return result


def hook_blocks_since(root: Path, since: str) -> int:
    records = common.read_jsonl(root / "harness/logs/hooks.jsonl")
    return sum(
        1 for r in records if r.get("decision") == "block" and str(r.get("time", "")) >= since
    )


def log_session(root: Path, record: dict[str, Any]) -> None:
    common.append_jsonl(root / SESSIONS_LOG, record)


def tree_state(root: Path) -> dict[str, Any]:
    """HEAD and the uncommitted paths, to recognize the interrupted work at a restart."""
    status = common.git(root, "status", "--porcelain", "--untracked-files=all")
    return {
        "head": common.git(root, "rev-parse", "HEAD").strip(),
        "dirty_files": sorted(line[3:] for line in status.splitlines() if line.strip()),
    }


def limit_fields(
    root: Path, result: SessionResult, wait_s: int | None, limited: bool
) -> dict[str, Any]:
    """Extra session record fields: a usage limit (only when it ended the session) or the
    text of an unclassified failure (change 0008)."""
    if limited and result.usage_limit is not None:
        limit = result.usage_limit
        return {
            "event": "usage_limit",
            "verify": "interrupted",
            "limit_text": limit.text,
            "resets_at": limit.resets_at.isoformat() if limit.resets_at else None,
            "wait_s": wait_s,
            **tree_state(root),
        }
    return {"error_text": result.error_text} if result.error_text else {}


def interrupted(root: Path, change_id: str, role: str | None = None) -> dict[str, Any] | None:
    """The last session record of this change if it was interrupted by a usage limit."""
    records = [
        r
        for r in common.read_jsonl(root / SESSIONS_LOG)
        if r.get("change") == change_id
        and (role is None or (r.get("role") == "planner") == (role == "planner"))
    ]
    if not records:
        return None
    last = records[-1]
    if last.get("event") != "usage_limit" or last.get("verify") != "interrupted":
        return None
    return last


def same_tree(root: Path, record: dict[str, Any]) -> bool:
    """True when HEAD and the uncommitted paths are exactly as the interrupted session left them."""
    return tree_state(root) == {
        "head": record.get("head"),
        "dirty_files": sorted(record.get("dirty_files") or []),
    }


def local_time(stamp: object) -> str:
    """HH:MM in local time for a UTC ISO timestamp from the session log."""
    try:
        return waiting.dt.datetime.fromisoformat(str(stamp)).astimezone().strftime("%H:%M")
    except ValueError:
        return str(stamp)


RESUME_NOTE = (
    "The previous {what} was interrupted by the usage limit at {at} and may have left uncommitted "
    "work. Run `git status` and `git diff` first and continue that work; do not discard it."
)


def prompt_text(name: str, extra: Sequence[str]) -> str:
    base = (common.HARNESS_DIR / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    return (
        base.rstrip() + "\n\n## This session\n\n" + "\n".join(f"- {line}" for line in extra) + "\n"
    )
