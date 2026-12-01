"""Start the next harness step in a new Terminal window (harness 2.1.0, docs/developer-guide.md).

Usage (owner only):
  .venv/bin/python harness/launch.py plan [--change NNNN] [--request TEXT] [--no-start]
  .venv/bin/python harness/launch.py build [--no-start]
  .venv/bin/python harness/launch.py watch [--no-start]

The owner's approval starts the agents, never an agent: `change.py new` (with a brief),
`change.py approve --gate 1` and `--gate 2` call this module after recording the decision, and
the /h: commands run it only through a command that asks the owner first (permissions.ask).

Steps:
  plan    plan.py for the change of the current branch, in the mode its gate record gives
          (draft for major and harness before gate 1, detail otherwise); `--continue` is added
          when the last planner session of the change ended unfinished.
  build   run_agent_loop.py in one window and `status.py --watch` in a second one.
  watch   only `status.py --watch`.

Each window runs one command line:
  cd <project> && env -u CLAUDECODE -u CLAUDE_CODE_... HARNESS_ROLE=<role> [caffeinate -i] \\
      .venv/bin/python harness/<script> ...
Terminal starts the window's shell itself (Apple Event `do script`), so the window does not
inherit the environment of the Claude Code session that asked for it; the `env -u` prefix
removes the session markers anyway, so the line is also safe to paste into an IDE terminal.
Agent steps (plan, build) run under `caffeinate -i` so the Mac does not sleep.

Nothing is started, and the exact command lines are printed instead, when `--no-start` is
given, `[tool.harness] auto_start = false`, HARNESS_AUTO_START=0, the platform is not macOS,
osascript is missing, or osascript fails.

Exit codes: 0 started or printed, 2 usage error.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common

STEPS = ("plan", "build", "watch")
# Variables Claude Code sets in its subprocesses; a launched window must not carry any of them.
SESSION_VARIABLES = (
    "CLAUDECODE",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SSE_PORT",
    "CLAUDE_PROJECT_DIR",
)
OFF = ("0", "false", "no", "off")


@dataclass(frozen=True)
class Window:
    title: str
    role: str
    script: str
    args: tuple[str, ...] = ()
    caffeinate: bool = False


def command_line(root: Path, cfg: common.Config, window: Window) -> str:
    """The one shell line a window runs (also printed as the fallback)."""
    parts = ["env", *_unset_args(), f"HARNESS_ROLE={window.role}"]
    if window.caffeinate:
        parts += ["caffeinate", "-i"]
    parts += [str(cfg.get("python")), f"harness/{window.script}", *window.args]
    return f"cd {shlex.quote(str(root))} && " + " ".join(shlex.quote(p) for p in parts)


def _unset_args() -> list[str]:
    args: list[str] = []
    for name in SESSION_VARIABLES:
        args += ["-u", name]
    return args


def applescript(line: str) -> str:
    escaped = line.replace("\\", "\\\\").replace('"', '\\"')
    return f'tell application "Terminal"\n  activate\n  do script "{escaped}"\nend tell'


def windows_for(
    root: Path,
    cfg: common.Config,
    step: str,
    *,
    change: common.Change,
    request: str | None,
) -> list[Window]:
    if step == "plan":
        plan = common.load_harness_module("plan")
        plan.mode_for(root, change)  # refuses a change that has nothing left to plan
        args: list[str] = [
            request or default_request(change),
            "--change",
            change.number,
        ]
        if plan.unfinished_record(root, change.id) is not None:
            args.append("--continue")
        return [Window("plan", "owner", "plan.py", tuple(args), caffeinate=True)]
    watch = Window("watch", "reviewer", "status.py", ("--watch",))
    if step == "build":
        record = common.approval(root, change.id)
        if not record["gate2"] or record["final"]:
            raise common.UsageError(f"{change.id} has no gate 2 (or is final); nothing to build")
        return [Window("build", "owner", "run_agent_loop.py", caffeinate=True), watch]
    return [watch]


def default_request(change: common.Change) -> str:
    brief = change.dir / "brief.md"
    text = f"Plan change {change.id} in the mode the harness gives you."
    if brief.exists():
        text += f" The brief from the owner is changes/{change.id}/brief.md; read it first."
    return text


def start_disabled(cfg: common.Config, no_start: bool) -> str | None:
    """Why nothing may be started, or None."""
    if no_start:
        return "--no-start"
    if os.environ.get("HARNESS_AUTO_START", "").strip().lower() in OFF:
        return "HARNESS_AUTO_START=0"
    if not bool(cfg.data.get("auto_start", True)):
        return "[tool.harness] auto_start = false"
    platform = os.environ.get("HARNESS_LAUNCH_PLATFORM") or sys.platform
    if platform != "darwin":
        return f"not macOS ({platform})"
    return None


def osascript_path() -> str | None:
    explicit = os.environ.get("HARNESS_OSASCRIPT")
    if explicit:
        return explicit if Path(explicit).exists() else None
    return shutil.which("osascript")


def clean_environment() -> dict[str, str]:
    """The environment for osascript itself: without the Claude Code session markers."""
    return {k: v for k, v in os.environ.items() if k not in SESSION_VARIABLES}


def print_fallback(reason: str, lines: Sequence[tuple[Window, str]]) -> None:
    print(f"Not started ({reason}). Run in a terminal outside Claude Code:")
    for window, line in lines:
        print(f"  [{window.title}] {line}")


def start(
    root: Path,
    cfg: common.Config,
    step: str,
    *,
    change: common.Change,
    request: str | None = None,
    no_start: bool = False,
) -> bool:
    """Start the step's windows; print the command lines instead when that is not possible.

    Returns True when every window was started.
    """
    windows = windows_for(root, cfg, step, change=change, request=request)
    lines = [(w, command_line(root, cfg, w)) for w in windows]
    reason = start_disabled(cfg, no_start)
    osascript = None if reason else osascript_path()
    if reason is None and osascript is None:
        reason = "osascript not found"
    if reason is not None or osascript is None:
        print_fallback(reason or "osascript not found", lines)
        return False
    for window, line in lines:
        try:
            result = subprocess.run(
                [osascript, "-e", applescript(line)],
                env=clean_environment(),
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print_fallback(f"osascript failed: {exc}", lines)
            return False
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()
            print_fallback(
                f"osascript failed: {detail[-1] if detail else result.returncode}",
                lines,
            )
            return False
        print(f"Started [{window.title}] in a new Terminal window: {line}")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="launch.py", description="Start a harness step in a new Terminal window."
    )
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("--change", help="the change (NNNN); default: the current branch")
    parser.add_argument("--request", help="plan: the owner's note for the planner")
    parser.add_argument("--no-start", action="store_true", help="only print the command lines")
    args = parser.parse_args(argv)
    common.require_owner("launch.py")
    root = common.find_root()
    cfg = common.load_config(root)
    if args.change:
        change = common.find_change(root, args.change)
    else:
        change = common.change_for_branch(root, common.current_branch(root), cfg.branch_prefix)
        if change is None:
            raise common.UsageError("not on a change branch; give --change NNNN")
    start(
        root,
        cfg,
        args.step,
        change=change,
        request=args.request,
        no_start=args.no_start,
    )
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
