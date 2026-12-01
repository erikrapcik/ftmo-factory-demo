"""Audit report of one change as Markdown (harness 1.4.0).

Usage:
  audit.py <NNNN | NNNN-slug> [--output FILE]

Read-only, any role. Collects in one document what an auditor or reviewer asks about a change:

  - the harness version it was built with (template version from the `Harness-Template`
    trailer of the last `adopt.py` commit before the change, `harness/VERSION`, and the
    template recorded in `harness/protected.lock` at the change's last commit);
  - its gates: when each was recorded in `harness/approvals.json` and by whom (the author
    and role trailer of the commit that recorded it);
  - its features and their verification state;
  - the agent sessions that built it: role, feature, session id, model, turns, cost, outcome
    (from `harness/logs/sessions.jsonl`; logs are local and gitignored, so the report says
    when they are missing);
  - its commits with their harness trailers;
  - verification results (`harness/logs/verify.jsonl`);
  - the reviewer findings (`changes/<id>/review.md`);
  - questions raised for it, open ones first.

Exit codes: 0 report written, 2 usage error (unknown change).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common

TRAILERS = ("Harness-Role", "Harness-Feature", "Harness-Lock", "Harness-Template")
GATE_EVENTS = (
    ("opened", "opened", r"open change"),
    ("gate1", "gate 1", r"gate 1 approved"),
    ("ready", "ready for gate 2", r"ready for gate 2"),
    ("gate2", "gate 2", r"gate 2 approved"),
    ("implemented", "implemented", r"implemented"),
    ("final", "final", r"(merged|rejected|withdrawn)"),
)
SEP = "\x1f"
REC = "\x1e"


@dataclass
class Commit:
    sha: str
    author: str
    date: str
    subject: str
    trailers: dict[str, str] = field(default_factory=dict)


def cell(value: object) -> str:
    """A value safe for one Markdown table cell."""
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip() or "-"


def table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return lines


def parse_trailers(body: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for key in TRAILERS:
        match = re.search(rf"(?mi)^{key}:\s*(.+?)\s*$", body)
        if match:
            found[key] = match.group(1)
    return found


def log_commits(root: Path, *args: str) -> list[Commit]:
    fmt = SEP.join(("%H", "%an", "%aI", "%s", "%B")) + REC
    out = common.git(root, "log", f"--format={fmt}", *args, check=False)
    commits: list[Commit] = []
    for raw in out.split(REC):
        parts = raw.strip("\n").split(SEP)
        if len(parts) != 5:
            continue
        sha, author, date, subject, body = parts
        commits.append(Commit(sha, author, date, subject, parse_trailers(body)))
    return commits


def change_commits(
    root: Path, cfg: common.Config, change: common.Change
) -> tuple[list[Commit], str]:
    """Commits of the change, newest first, and where they were found."""
    branch = common.find_change_branch(root, change.id, cfg.branch_prefix)
    if branch is not None:
        tip = common.git(root, "rev-parse", branch).strip()
        base = common.git(root, "merge-base", cfg.main_branch, branch, check=False).strip()
        # A branch already merged into main (base == tip) has no own span: search by name.
        if base and base != tip:
            commits = log_commits(root, f"{base}..{branch}")
            if commits:
                return commits, f"branch {branch}"
    features = {f["id"] for f in common.load_features(root)["features"] if f["change"] == change.id}
    prefixes = (f"{change.number}:", *(f"{fid}:" for fid in features))
    commits = [c for c in log_commits(root, "HEAD") if c.subject.startswith(prefixes)]
    return commits, "history of HEAD (commits named after the change or its features)"


def harness_version(root: Path, commits: list[Commit]) -> list[tuple[str, str]]:
    """What harness built the change: rows of (source, value)."""
    rows: list[tuple[str, str]] = []
    oldest = commits[-1].sha if commits else "HEAD"
    newest = commits[0].sha if commits else "HEAD"
    adopted = [
        c
        for c in log_commits(root, newest, "--grep=^Harness-Template:")
        if "Harness-Template" in c.trailers
    ]
    before = [
        c
        for c in log_commits(root, oldest, "--grep=^Harness-Template:")
        if "Harness-Template" in c.trailers
    ]
    if before:
        rows.append(
            (
                "template adopted before the change",
                f"{before[0].trailers['Harness-Template']} ({before[0].sha[:8]}, {before[0].date[:10]})",
            )
        )
    during = [c for c in adopted if c.sha not in {b.sha for b in before}]
    for commit in reversed(during):
        rows.append(
            (
                "template adopted during the change",
                f"{commit.trailers['Harness-Template']} ({commit.sha[:8]}, {commit.date[:10]})",
            )
        )
    version = common.show_file(root, newest, "harness/VERSION")
    if version:
        rows.append(("harness/VERSION at the last commit", version.strip()))
    lock = common.show_file(root, newest, "harness/protected.lock")
    if lock:
        try:
            template = json.loads(lock).get("template")
        except json.JSONDecodeError:
            template = None
        if template:
            rows.append(("template in protected.lock at the last commit", str(template)))
    if not rows:
        rows.append(("harness", "unknown (no Harness-Template trailer, no harness/VERSION)"))
    return rows


def gate_rows(root: Path, change: common.Change) -> list[list[object]]:
    record = common.load_approvals(root)["changes"].get(change.id, {})
    history = log_commits(root, "--all", f"--grep=^{change.number}: ")
    rows: list[list[object]] = []
    for key, label, pattern in GATE_EVENTS:
        when = record.get(key) if key != "ready" else None
        commit = next(
            (c for c in history if re.match(rf"^{change.number}: {pattern}\b", c.subject)), None
        )
        if when is None and commit is None:
            continue
        who = commit.author if commit else None
        role = commit.trailers.get("Harness-Role") if commit else None
        rows.append(
            [
                label,
                when or (commit.date if commit else None),
                f"{who} ({role})" if who and role else who,
                commit.sha[:8] if commit else None,
            ]
        )
    if record.get("retroactive"):
        rows.append(["retroactive", "yes", None, None])
    return rows


def session_rows(
    root: Path, change: common.Change
) -> tuple[list[list[object]], dict[str, float], bool]:
    path = root / "harness/logs/sessions.jsonl"
    records = [r for r in common.read_jsonl(path) if r.get("change") == change.id]
    rows: list[list[object]] = []
    turns = 0.0
    cost = 0.0
    for r in records:
        outcome = r.get("verify") or r.get("stop_reason")
        if r.get("unfinished"):
            outcome = f"unfinished: {r.get('unfinished_reason')}"
        rows.append(
            [
                str(r.get("start", ""))[:19],
                r.get("role"),
                r.get("feature") or r.get("mode"),
                r.get("session_id"),
                r.get("model"),
                r.get("turns"),
                f"{r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), int | float) else None,
                outcome,
            ]
        )
        turns += float(r.get("turns") or 0)
        cost += float(r.get("cost_usd") or 0)
    return rows, {"sessions": len(records), "turns": turns, "cost": cost}, path.exists()


def verify_rows(root: Path, features: set[str]) -> list[list[object]]:
    return [
        [
            str(r.get("time", ""))[:19],
            r.get("feature"),
            "passed" if r.get("ok") else "failed",
            r.get("step"),
            str(r.get("commit") or "")[:8],
        ]
        for r in common.read_jsonl(root / "harness/logs/verify.jsonl")
        if r.get("feature") in features
    ]


def question_blocks(root: Path, change: common.Change, features: set[str]) -> list[common.Question]:
    related = [
        q
        for q in common.load_questions(root)
        if change.id in q.text or f"change {change.number}" in q.text or set(q.features) & features
    ]
    return sorted(related, key=lambda q: (q.status != "open", q.id))


def demote(markdown: str, levels: int = 2) -> str:
    """Push headings down so an embedded document nests under the report's headings."""
    return re.sub(
        r"(?m)^(#{1,6}) ", lambda m: "#" * min(6, len(m.group(1)) + levels) + " ", markdown
    )


def report(root: Path, cfg: common.Config, ref: str) -> str:
    change = common.find_change(root, ref)
    document = common.load_features(root)
    features = [f for f in document["features"] if f["change"] == change.id]
    feature_ids = {f["id"] for f in features}
    commits, source = change_commits(root, cfg, change)
    out: list[str] = [
        f"# Audit: change {change.id}",
        "",
        f"Generated {common.now_utc()} by `harness/audit.py` from the repository and local logs.",
        "",
        *table(
            ["Field", "Value"],
            [
                ["Title", change.front.get("title")],
                ["Class", change.cls],
                ["Status", change.status],
                ["Branch", common.find_change_branch(root, change.id, cfg.branch_prefix)],
            ],
        ),
        "",
        "## Harness",
        "",
        *table(["Source", "Value"], harness_version(root, commits)),
        "",
        "## Gates",
        "",
    ]
    gates = gate_rows(root, change)
    out += (
        table(["Event", "When", "Recorded by", "Commit"], gates) if gates else ["No gate recorded."]
    )
    out += ["", "## Features", ""]
    out += (
        table(
            ["ID", "Title", "Status", "Verified at", "Verified commit"],
            [
                [
                    f["id"],
                    f["title"],
                    f["status"],
                    f["verified_at"],
                    str(f["verified_commit"] or "")[:8],
                ]
                for f in features
            ],
        )
        if features
        else ["No features."]
    )
    rows, totals, have_logs = session_rows(root, change)
    out += ["", "## Agent sessions", ""]
    if not have_logs:
        out.append(
            "No session log on this machine (`harness/logs/` is local and gitignored); run the "
            "audit where the sessions ran."
        )
    elif rows:
        out += table(
            [
                "Start (UTC)",
                "Role",
                "Feature or mode",
                "Session",
                "Model",
                "Turns",
                "Cost USD",
                "Outcome",
            ],
            rows,
        )
        out += [
            "",
            f"Total: {totals['sessions']} session(s), {int(totals['turns'])} turns, "
            f"{totals['cost']:.2f} USD (indicative on a subscription).",
        ]
    else:
        out.append("No agent session recorded for this change.")
    out += ["", "## Commits", "", f"Source: {source}.", ""]
    out += (
        table(
            ["Commit", "Date", "Author", "Subject", "Trailers"],
            [
                [
                    c.sha[:8],
                    c.date[:19],
                    c.author,
                    c.subject,
                    ", ".join(f"{k}: {v}" for k, v in c.trailers.items()),
                ]
                for c in reversed(commits)
            ],
        )
        if commits
        else ["No commits found."]
    )
    verifies = verify_rows(root, feature_ids)
    out += ["", "## Verification results", ""]
    out += (
        table(["Time (UTC)", "Feature", "Result", "Failed step", "Commit"], verifies)
        if verifies
        else ["No verification recorded on this machine."]
    )
    review = change.dir / "review.md"
    out += ["", "## Reviewer findings", ""]
    if review.exists() and review.read_text(encoding="utf-8").strip():
        out.append(demote(review.read_text(encoding="utf-8").strip()))
    else:
        out.append("No review.md.")
    questions = question_blocks(root, change, feature_ids)
    open_count = sum(1 for q in questions if q.status == "open")
    out += ["", "## Questions", "", f"{open_count} open, {len(questions) - open_count} other.", ""]
    for q in questions:
        out += [
            f"### {q.id} ({q.status}): {q.title}",
            "",
            demote(q.text.split("\n", 1)[1].strip(), 3),
            "",
        ]
    return "\n".join(out).rstrip() + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="audit.py", description="Markdown audit report of a change."
    )
    parser.add_argument("change", help="NNNN or NNNN-slug")
    parser.add_argument("--output", help="write the report to this file instead of stdout")
    args = parser.parse_args(argv)
    root = common.find_root()
    cfg = common.load_config(root)
    text = report(root, cfg, args.change)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"audit: wrote {args.output}")
    else:
        sys.stdout.write(text)
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
