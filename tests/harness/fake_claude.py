"""A fake `claude` executable for loop and planner tests: no network, no cost.

Behavior per call comes from the JSON list in FAKE_CLAUDE_PLAN (the last entry repeats).
Each call is recorded in FAKE_CLAUDE_LOG (argv, HARNESS_ROLE, session markers, cwd).

Actions (key "kind"):
  pass      write a passing feature test for the session's feature, commit, run
            verify_feature.py, append a progress block, commit
  fail      write a failing feature test, commit, run verify_feature.py (which fails)
  noop      do nothing
  dirty     leave an untracked file behind
  error     report is_error and exit 1
  bad_json  print something that is not JSON
  usage_limit  end with the subscription limit message (change 0008); keys: reset (for
            example "4:00am", or null for no reset time), channel ("result" or "stderr"),
            dirty (true: leave a modified tracked file behind first)
  silent    sleep `sleep` seconds without any event, then end like noop
  pass_then_limit  like pass, then end with the limit message (verify already passed)
  agent_says_limit  the agent itself writes limit wording, then the session fails (error)
  no_result  stream events but no result event, exit 0
  big       like pass, but also add `lines` (default 50) lines of product code, so the
            feature can exceed the diff size cap (harness 1.4.0)
  max_turns  end with subtype error_max_turns (harness 1.4.0); key dirty (true: leave a
            modified tracked file behind first)
Optional keys: cost (float), turns (int).

With `--output-format stream-json` (the loop since change 0008) the fake streams events: a
system init event, one assistant tool_use event per action it performs, and the result event.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2] / "harness"


def git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


def commit(message: str, feature: str, role: str) -> None:
    git("add", "-A")
    git(
        "commit",
        "-q",
        "-m",
        message,
        "--trailer",
        f"Harness-Role: {role}",
        "--trailer",
        f"Harness-Feature: {feature}",
    )


def write_test(feature: str, passing: bool) -> None:
    body = (
        "def test_fake():\n    assert True\n" if passing else "def test_fake():\n    assert False\n"
    )
    target = Path(f"tests/features/test_{feature}_fake.py")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")


def progress(feature: str, role: str, session: str) -> None:
    with Path("progress.md").open("a", encoding="utf-8") as handle:
        handle.write(
            f"\n## 2026-11-28 10:00 | {role} | {feature} | session {session}\n- Did: fake\n"
            "- Verification: passed\n- Decisions and surprises: none\n- Next session should know: none\n"
        )


STREAM = False


def emit(event: dict) -> None:  # type: ignore[type-arg]
    if STREAM:
        print(json.dumps(event), flush=True)


def tool(name: str, **tool_input: str) -> None:
    emit(
        {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]},
        }
    )


def main() -> int:
    global STREAM
    argv = sys.argv[1:]
    prompt = argv[argv.index("-p") + 1] if "-p" in argv else ""
    session = argv[argv.index("--session-id") + 1] if "--session-id" in argv else "fake"
    role = os.environ.get("HARNESS_ROLE", "")
    counter = Path(os.environ["FAKE_CLAUDE_COUNTER"])
    index = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(index + 1))
    plan = json.loads(os.environ.get("FAKE_CLAUDE_PLAN", '[{"kind": "noop"}]'))
    action = plan[min(index, len(plan) - 1)]
    with Path(os.environ["FAKE_CLAUDE_LOG"]).open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "argv": argv,
                    "role": role,
                    "cwd": str(Path.cwd()),
                    "prompt": prompt,
                    "claudecode": os.environ.get("CLAUDECODE"),
                    "child": os.environ.get("CLAUDE_CODE_CHILD_SESSION"),
                }
            )
            + "\n"
        )
    STREAM = "stream-json" in argv
    emit({"type": "system", "subtype": "init", "session_id": session})
    match = re.search(r"Your feature for this session: (F\d+)", prompt)
    feature = match.group(1) if match else ""
    kind = action["kind"]
    if kind in ("pass", "fail", "pass_then_limit", "big") and feature:
        tool("Write", file_path=f"tests/features/test_{feature}_fake.py")
        write_test(feature, kind != "fail")
        if kind == "big":
            lines = int(action.get("lines", 50))
            Path(f"src/big_{feature.lower()}.py").write_text(
                "".join(f"X{i} = {i}\n" for i in range(lines)), encoding="utf-8"
            )
        tool("Bash", command=f".venv/bin/python harness/verify_feature.py {feature}")
        commit(f"{feature}: fake implementation", feature, role)
        subprocess.run(
            [sys.executable, str(HARNESS / "verify_feature.py"), feature],
            capture_output=True,
            check=False,
        )
        if kind in ("pass", "pass_then_limit"):
            progress(feature, role, session)
            commit(f"{feature}: progress", feature, role)
    elif kind == "dirty":
        Path("src/dirty.py").write_text("X = 1\n", encoding="utf-8")
    elif kind == "silent":
        time.sleep(float(action.get("sleep", 1)))
    if kind == "agent_says_limit":
        emit(
            {
                "type": "assistant",
                "message": {
                    "model": "claude-sonnet",
                    "content": [
                        {"type": "text", "text": "You've hit your session limit · resets 4:00am"}
                    ],
                },
            }
        )
        kind = "error"
    if kind == "no_result":
        tool("Read", file_path="CLAUDE.md")
        return 0
    if kind == "pass_then_limit":
        kind = "usage_limit"
    if kind == "usage_limit":
        if action.get("dirty"):
            tool("Edit", file_path="progress.md")
            with Path("progress.md").open("a", encoding="utf-8") as handle:
                handle.write("\nhalf done\n")
        reset = action.get("reset", "4:00am")
        text = "You've hit your session limit" + (f" · resets {reset}" if reset else "")
        if action.get("channel") == "stderr":
            print(text, file=sys.stderr)
            return 1
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": True,
                    "result": text,
                    "session_id": session,
                    "num_turns": 1,
                    "total_cost_usd": 0.0,
                }
            ),
            flush=True,
        )
        return 1
    if kind == "max_turns":
        if action.get("dirty"):
            tool("Edit", file_path="progress.md")
            with Path("progress.md").open("a", encoding="utf-8") as handle:
                handle.write("\nplanner half done\n")
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "error_max_turns",
                    "is_error": True,
                    "result": "",
                    "session_id": session,
                    "num_turns": action.get("turns", 80),
                    "total_cost_usd": action.get("cost", 0.5),
                }
            ),
            flush=True,
        )
        return 1
    if kind == "bad_json":
        print("this is not json")
        return 0
    print(
        json.dumps(
            {
                "type": "result",
                "subtype": "error_during_execution" if kind == "error" else "success",
                "is_error": kind == "error",
                "result": f"fake {kind}",
                "session_id": session,
                "num_turns": action.get("turns", 3),
                "total_cost_usd": action.get("cost", 0.1),
            }
        )
    )
    return 1 if kind == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
