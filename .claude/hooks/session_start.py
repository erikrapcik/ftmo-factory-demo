"""SessionStart hook: a short status summary that goes into the session's context.

Prints role, branch, session id, the current change, the next feature, open questions,
integrity status and the three most recent progress entries. Records HEAD at session start
for the Stop hook. Never blocks.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import _hooklib
from _hooklib import common


def handler(root: Path, data: dict[str, Any]) -> None:
    role = common.current_role()
    session = str(data.get("session_id") or "unknown")
    cfg = common.load_config(root)
    branch = common.current_branch(root)
    lines = [
        f"Harness session start | role: {role or 'UNDECLARED'} | branch: {branch} | session {session}",
        f"Now: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M')} (local time); use it in your progress.md header.",
    ]
    if role is None:
        lines.append(
            "Reminder: HARNESS_ROLE is not set. Protected paths are read only in this session; "
            "start as HARNESS_ROLE=owner claude to change the harness."
        )
    if branch == cfg.main_branch:
        lines.append(
            "You are on main: no agent works here; changes happen on change/NNNN-<slug> branches."
        )
    change = common.change_for_branch(root, branch, cfg.branch_prefix)
    if change:
        lines.append(f"Change: {change.id} | class {change.cls} | status {change.status}")
    verify = common.load_harness_module("verify_feature")
    document = common.load_features(root)
    nxt = verify.next_feature(root, document, change.id if change else None)
    lines.append(
        f"Next feature: {nxt['id']} {nxt['title']}" if nxt else "Next feature: none buildable"
    )
    lines.append(f"Open questions: {len(common.open_questions(root))}")
    integrity = common.load_harness_module("integrity")
    result = integrity.check(root, cfg)
    lines.append(
        "Integrity: ok"
        if result.ok
        else f"Integrity: {len(result.lines())} problem(s); see integrity.py check"
    )
    entries = common.load_progress(root)[-3:]
    if entries:
        lines.append("Recent progress:")
        for entry in entries:
            nxt_line = next(
                (
                    ln
                    for ln in entry.text.splitlines()
                    if ln.startswith("- Next session should know:")
                ),
                "",
            )
            lines.append(f"  {entry.header[3:]}")
            if nxt_line:
                lines.append(f"    {nxt_line[2:]}")
    lines.append(
        f"Use 'session {session}' in your progress.md header. Context: .venv/bin/python harness/context.py <ID>"
    )
    print("\n".join(lines))
    state = root / "harness/state" / f"session-{session}.json"
    try:
        state.parent.mkdir(parents=True, exist_ok=True)
        common.write_json(
            state, {"head": common.head_commit(root), "role": role, "started": common.now_utc()}
        )
    except OSError:
        pass


if __name__ == "__main__":
    _hooklib.run("session_start", handler)
