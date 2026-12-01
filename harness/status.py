"""Progress of the current change and of a running loop or planner session (change 0008).

Usage (any role, read only; the owner runs it in a second terminal next to the loop):
  .venv/bin/python harness/status.py [--watch] [--interval S] [--json]

Shows the change's features (done, remaining, blocked), open questions, the last sessions from
harness/logs/sessions.jsonl and, while a loop or planner runs, the live state from
harness/state/loop-live.json (session, feature, step, last action, elapsed, waiting until).
`--watch` refreshes every few seconds until Ctrl-C.

Exit codes: 0 ok, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_session
import common
import session_view


def snapshot(root: Path) -> dict[str, Any]:
    cfg = common.load_config(root)
    branch = common.current_branch(root)
    change = common.change_for_branch(root, branch, cfg.branch_prefix) if branch else None
    change_id = change.id if change else None
    features = [
        f
        for f in common.load_features(root)["features"]
        if change_id
        and f["change"] == change_id
        and f["status"] not in ("idea", "dropped", "retired")
    ]
    done = sum(1 for f in features if f["status"] == "done")
    live = session_view.read_live(root)
    if live and not _alive(live.get("pid")):
        live = None
    sessions = [
        r
        for r in common.read_jsonl(root / agent_session.SESSIONS_LOG)
        if change_id is None or r.get("change") == change_id
    ][-5:]
    return {
        "branch": branch,
        "change": change_id,
        "features": {
            "done": done,
            "total": len(features),
            "remaining": len(features) - done,
            "blocked": [f["id"] for f in features if f["status"] == "blocked"],
        },
        "open_questions": [q.id for q in common.open_questions(root)],
        "live": live,
        "recent_sessions": [
            {
                "end": r.get("end"),
                "role": r.get("role"),
                "feature": r.get("feature"),
                "verify": r.get("verify"),
                "event": r.get("event"),
                "turns": r.get("turns"),
            }
            for r in sessions
        ],
    }


def _alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def render(data: dict[str, Any]) -> str:
    f = data["features"]
    out = [
        f"branch {data['branch']}  change {data['change'] or '-'}",
        f"features: done {f['done']}/{f['total']}, remaining {f['remaining']}, "
        f"blocked {len(f['blocked'])}{' (' + ', '.join(f['blocked']) + ')' if f['blocked'] else ''}",
        f"open questions: {len(data['open_questions'])}"
        + (f" ({', '.join(data['open_questions'])})" if data["open_questions"] else ""),
    ]
    live = data["live"]
    if live is None:
        out.append("live: no loop or planner session running")
    elif live.get("waiting_until"):
        out.append(f"live: waiting for the usage limit until {live['waiting_until'][11:16]}")
    else:
        out.append(
            f"live: session {live.get('session')} {live.get('role')} {live.get('feature')} "
            f"{live.get('area')} | {live.get('step')} | {session_view.mmss(live.get('elapsed_s', 0))} "
            f"| {live.get('last_action') or '-'} | quiet {session_view.mmss(live.get('quiet_s', 0))}"
        )
    if data["recent_sessions"]:
        out.append("recent sessions:")
        for r in data["recent_sessions"]:
            outcome = r["event"] or r["verify"] or "-"
            out.append(
                f"  {str(r['end'])[:16]}  {r['role']:<11} {r['feature'] or '-':<6} {outcome} "
                f"(turns {r['turns']})"
            )
    return "\n".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="status.py", description="Progress of the current change and of a running loop."
    )
    parser.add_argument("--watch", action="store_true", help="refresh until Ctrl-C")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--count", type=int, default=0, help=argparse.SUPPRESS)  # tests
    args = parser.parse_args(argv)
    root = common.find_root()
    shown = 0
    try:
        while True:
            data = snapshot(root)
            text = json.dumps(data, indent=2) if args.json else render(data)
            if args.watch and sys.stdout.isatty():
                print("\033[2J\033[H", end="")
            print(text, flush=True)
            shown += 1
            if not args.watch or (args.count and shown >= args.count):
                return common.EXIT_OK
            print(f"\n(refreshing every {args.interval:g} s, Ctrl-C to stop)", flush=True)
            time.sleep(max(0.0, args.interval))
    except KeyboardInterrupt:
        return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
