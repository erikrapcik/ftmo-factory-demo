"""Unattended coding loop: one `claude -p` session per feature until the change is built.

Usage (owner, from a plain terminal, never inside Claude Code):
  .venv/bin/python harness/run_agent_loop.py [--max-sessions N] [--max-turns N]
      [--stall-limit N] [--max-attempts N] [--max-cost-usd X] [--dry-run]

Limits come from [tool.harness.loop] in pyproject.toml, overridden by environment variables
(MAX_SESSIONS, MAX_TURNS, STALL_LIMIT, MAX_ATTEMPTS, MAX_COST_USD) and then by flags.
Cost is reported by Claude Code as an estimate; MAX_COST_USD is optional and off by default.

Each iteration picks the role (initializer while the first feature of the configured
`initializer_change` is not done, coding afterwards), picks the feature (the initializer's
feature, or `verify_feature.py --next`), runs one session with HARNESS_ROLE set and appends a
record to harness/logs/sessions.jsonl. A feature that fails MAX_ATTEMPTS sessions gets a
question in harness/questions.md and is marked blocked.

Usage limits of the subscription (change 0008): a session ended by the limit is logged as
`usage_limit`, never counts toward MAX_ATTEMPTS or STALL_LIMIT and never blocks a feature. The
loop waits until the stated reset (or backs off 15, 30, 60 minutes) within HARNESS_MAX_WAIT
(default 8h), then runs a fresh session on the same feature that continues the interrupted
work. A dirty tree is accepted only after such a logged interruption.

Progress (change 0008): a live line per session, a summary after each session, a warning after
HARNESS_SILENCE_WARN (default 5m) without agent activity, harness/state/loop-live.json for
`harness/status.py --watch`, and a macOS notification when the loop stops (HARNESS_NOTIFY=0
turns it off). Run it under `caffeinate -i` so the Mac does not sleep.

Before each session (harness 1.4.0) the loop runs the regression set. A red regression
together with an open question stops the loop at once (`red_regression_with_open_question`):
an agent cannot repair the base while the owner's answer is pending, and every further session
would start from a broken state. A red regression without open questions is passed to the
session, which must repair it first (INV-003).

A session whose last verification failed at the diff size cap does not retry the feature:
the loop writes a "split the feature" question and blocks the feature at once (unless the
agent already asked). The cap is never raised automatically.

Stops on: max sessions, optional cost budget, STALL_LIMIT sessions in a row without a newly
passing feature, nothing buildable left (done, blocked or waiting), a dirty tree after a
session, a usage limit beyond the wait budget, or Ctrl-C. Refuses to start on main, off a
change branch, with a dirty tree (unless the last session was interrupted by a usage limit),
inside a Claude Code session, or while another loop holds harness/state/loop.lock.

Exit codes: 0 the change is complete, 1 stopped for another reason, 2 refused to start.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_session
import common
import notify
import session_view
import waiting

LOCK = "harness/state/loop.lock"
ATTEMPTS = "harness/state/attempts.json"


@dataclass
class Limits:
    max_sessions: int
    max_turns: int
    stall_limit: int
    max_attempts: int
    max_cost_usd: float | None
    session_timeout_s: int
    max_wait_s: int = waiting.DEFAULT_MAX_WAIT_S
    silence_warn_s: int = 300
    notify: bool = True


@dataclass
class Summary:
    sessions: int = 0
    passed: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    blocked: list[str] = field(default_factory=list)
    stop_reason: str = ""
    next_action: str = ""
    usage_limits: int = 0
    waited_s: int = 0
    resets_at: str | None = None


def load_limits(cfg: common.Config, args: argparse.Namespace) -> Limits:
    loop: dict[str, Any] = dict(cfg.get("loop"))

    def pick(name: str, env: str, cast: Any, default: Any) -> Any:
        flag = getattr(args, name)
        if flag is not None:
            return cast(flag)
        if os.environ.get(env):
            return cast(os.environ[env])
        value = loop.get(name, default)
        return None if value is None else cast(value)

    return Limits(
        max_sessions=pick("max_sessions", "MAX_SESSIONS", int, 10),
        max_turns=pick("max_turns", "MAX_TURNS", int, 80),
        stall_limit=pick("stall_limit", "STALL_LIMIT", int, 3),
        max_attempts=pick("max_attempts", "MAX_ATTEMPTS", int, 3),
        max_cost_usd=pick("max_cost_usd", "MAX_COST_USD", float, None),
        session_timeout_s=int(loop.get("session_timeout_s", 3600)),
        max_wait_s=waiting.parse_duration(
            os.environ.get("HARNESS_MAX_WAIT") or loop.get("max_wait"), waiting.DEFAULT_MAX_WAIT_S
        ),
        silence_warn_s=waiting.parse_duration(
            os.environ.get("HARNESS_SILENCE_WARN") or loop.get("silence_warn"), 300
        ),
        notify=notify.enabled(loop.get("notify", True)),
    )


@contextlib.contextmanager
def loop_lock(root: Path) -> Iterator[None]:
    path = root / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            pid = int(path.read_text(encoding="utf-8").strip() or "0")
        except ValueError:
            pid = 0
        alive = False
        if pid > 0:
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                alive = False
            except PermissionError:
                alive = True
        if alive:
            raise common.UsageError(f"another loop is running (pid {pid}, {LOCK})")
        path.unlink()
    with path.open("x", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def initializer_feature(document: dict[str, Any], cfg: common.Config) -> dict[str, Any] | None:
    """The environment marker feature: first feature of the initializer change without dependencies.

    Selected by the `change` field (configured `initializer_change`), never by a literal ID.
    """
    change = cfg.get("loop").get("initializer_change")
    if not change:
        return None
    candidates = [
        f
        for f in document["features"]
        if f["change"] == change
        and f["status"] not in ("idea", "dropped", "retired")
        and not f["depends_on"]
    ]
    candidates.sort(key=lambda f: (f["priority"], f["id"]))
    return candidates[0] if candidates else None


def choose(root: Path, cfg: common.Config, change_id: str) -> tuple[str, dict[str, Any] | None]:
    verify = common.load_harness_module("verify_feature")
    document = common.load_features(root)
    marker = initializer_feature(document, cfg)
    if marker is not None and marker["status"] != "done":
        if marker["change"] == change_id and verify.eligible(root, document, marker):
            return "initializer", marker
        return "initializer", None
    return "coding", verify.next_feature(root, document, change_id)


def why_nothing(root: Path, change_id: str) -> tuple[str, str]:
    document = common.load_features(root)
    features = [
        f
        for f in document["features"]
        if f["change"] == change_id and f["status"] not in ("idea", "dropped", "retired")
    ]
    if features and all(f["status"] == "done" for f in features):
        return "change_complete", f"run change.py close {change_id[:4]} and open the PR"
    if any(f["status"] == "blocked" for f in features) or common.open_questions(root):
        return (
            "blocked_by_questions",
            "answer the open questions in harness/questions.md, then unblock the features",
        )
    return "no_buildable_features", "check dependencies with verify_feature.py --status"


def read_attempts(root: Path) -> dict[str, int]:
    path = root / ATTEMPTS
    return {str(k): int(v) for k, v in common.read_json(path).items()} if path.exists() else {}


def write_attempts(root: Path, attempts: dict[str, int]) -> None:
    path = root / ATTEMPTS
    path.parent.mkdir(parents=True, exist_ok=True)
    common.write_json(path, attempts)


def last_failure(root: Path, feature_id: str) -> str:
    records = [
        r
        for r in common.read_jsonl(root / "harness/logs/verify.jsonl")
        if r.get("feature") == feature_id and not r.get("ok")
    ]
    if not records:
        return "no verification failure was logged (the session may not have reached verify)"
    last = records[-1]
    return f"step '{last.get('step')}': " + " ".join(str(last.get("output", "")).split())[:600]


def block_feature(
    root: Path,
    change_id: str,
    feature: dict[str, Any],
    attempts: int,
    *,
    title: str | None = None,
    question: str | None = None,
    options: Sequence[str] = (
        "The spec or an acceptance test is wrong or ambiguous: fix it through the change.",
        "The feature is too large: split it into smaller features.",
        "Drop the feature.",
    ),
) -> str:
    qid = common.next_question_id(root)
    title = title or f"{feature['id']} did not pass after {attempts} sessions"
    question = question or (
        f"{feature['id']} ({feature['title']}) failed verification in {attempts} consecutive "
        f"sessions. Last failure: {last_failure(root, feature['id'])}"
    )
    listed = "".join(f"  {n}. {text}\n" for n, text in enumerate(options, 1))
    entry = (
        f"\n## {qid}: {title}\n"
        f"- Status: open\n"
        f"- Asked: {common.today()} by loop, feature {feature['id']}, change {change_id}\n"
        f"- Question: {question}\n"
        f"- Options considered:\n{listed}"
        f"- Owner answer:\n"
    )
    with (root / common.QUESTIONS).open("a", encoding="utf-8") as handle:
        handle.write(entry)
    document = common.load_features(root)
    for item in document["features"]:
        if item["id"] == feature["id"]:
            item["status"] = "blocked"
            item["blocked_by"] = qid
    common.save_features(root, document)
    common.git(root, "add", common.QUESTIONS, common.FEATURE_LIST)
    common.git(
        root,
        "commit",
        "-q",
        "-m",
        f"{feature['id']}: blocked by {qid}",
        "-m",
        f"Harness-Role: loop\nHarness-Feature: {feature['id']}",
    )
    return qid


def diff_cap_failure(root: Path, feature_id: str, since: str) -> str | None:
    """The diff size failure of this feature's last verification since `since`, or None."""
    records = [
        r
        for r in common.read_jsonl(root / "harness/logs/verify.jsonl")
        if r.get("feature") == feature_id and str(r.get("time", "")) >= since
    ]
    if records and not records[-1].get("ok") and records[-1].get("step") == "diff size":
        return " ".join(str(records[-1].get("output", "")).split())[:400]
    return None


def block_for_split(root: Path, change_id: str, feature: dict[str, Any], detail: str) -> str | None:
    """Harness 1.4.0: a feature over the diff size cap gets a "split the feature" question at
    once, unless an open question already names it. The cap is never raised automatically."""
    if any(feature["id"] in q.features for q in common.open_questions(root)):
        return None
    return block_feature(
        root,
        change_id,
        feature,
        1,
        title=f"Split {feature['id']}: over the diff size cap",
        question=(
            f"{feature['id']} ({feature['title']}) is larger than one reviewable step: {detail}"
        ),
        options=(
            "Split the feature into smaller features through the change (planner), each under the cap.",
            "Drop parts of the feature that are not needed.",
        ),
    )


RED_NOTE = (
    "The regression set is red before this session starts ({detail}). Repair it first, as its "
    "own commit, before you work on your feature (INV-003)."
)


def regression_gate(root: Path, cfg: common.Config) -> tuple[bool, str]:
    """(green, short detail) of the regression set before a session."""
    verify = common.load_harness_module("verify_feature")
    result = verify.run_regression(root, cfg, common.load_features(root))
    if result.ok:
        return True, ""
    lines = [line for line in result.output.splitlines() if line.strip()]
    failed = [line for line in lines if line.startswith(("FAILED", "ERROR"))]
    return False, "; ".join((failed or lines[-3:])[:5])[:600]


def session_prompt(
    role: str,
    feature: dict[str, Any],
    change_id: str,
    attempt: int,
    resume: dict[str, Any] | None = None,
    red: str | None = None,
) -> str:
    extra = [
        f"Role: {role} (HARNESS_ROLE is set for you; never change it).",
        f"Change: {change_id} (branch change/{change_id}).",
        f"Your feature for this session: {feature['id']} ({feature['title']}). Work on this feature only.",
        f"Attempt {attempt} for this feature.",
    ]
    if resume is not None:
        extra.append(
            agent_session.RESUME_NOTE.format(
                what=f"session on {feature['id']}", at=agent_session.local_time(resume.get("end"))
            )
        )
    if red:
        extra.append(RED_NOTE.format(detail=red))
    return agent_session.prompt_text(role, extra)


def progress(root: Path, change_id: str) -> dict[str, Any]:
    features = [
        f
        for f in common.load_features(root)["features"]
        if f["change"] == change_id and f["status"] not in ("idea", "dropped", "retired")
    ]
    done = sum(1 for f in features if f["status"] == "done")
    return {
        "done": done,
        "total": len(features),
        "remaining": len(features) - done,
        "blocked": sum(1 for f in features if f["status"] == "blocked"),
        "questions": len(common.open_questions(root)),
    }


def progress_line(change_id: str, p: dict[str, Any]) -> str:
    return (
        f"change {change_id[:4]}: done {p['done']}/{p['total']}, remaining {p['remaining']}, "
        f"blocked {p['blocked']}, open questions {p['questions']}"
    )


def resumable(root: Path, change_id: str) -> dict[str, Any] | None:
    """The interrupted coding or initializer session to continue, or None.

    Only when the last session of the change was ended by a usage limit, HEAD and the
    uncommitted paths are exactly as that session left them, and its feature is still
    buildable (todo, dependencies done, not blocked). Otherwise a dirty tree is refused and
    the loop chooses features as usual (gate 2 review of change 0008).
    """
    record = agent_session.interrupted(root, change_id, role="coding")
    if record is None or record.get("role") == "planner" or not record.get("feature"):
        return None
    if not agent_session.same_tree(root, record):
        return None
    verify = common.load_harness_module("verify_feature")
    document = common.load_features(root)
    feature = common.features_by_id(document).get(str(record["feature"]))
    if (
        feature is None
        or feature["status"] != "todo"
        or not verify.eligible(root, document, feature)
    ):
        return None
    return record


def wait_for_reset(
    root: Path,
    limits: Limits,
    plan: waiting.WaitPlan,
    summary: Summary,
    limit: waiting.Limit,
    change_id: str,
) -> int | None:
    """Plan and perform the wait after a usage limit; None means the loop must stop."""
    at = waiting.now()
    wait, why = plan.next_wait(limit, at)
    summary.usage_limits = plan.limits
    if wait is None:
        summary.resets_at = limit.resets_at.isoformat() if limit.resets_at else None
        return None
    until = at + waiting.dt.timedelta(seconds=wait)
    print(
        f"    usage limit: {why} ({waiting.format_duration(wait)}, until {until:%H:%M})", flush=True
    )
    if wait > 3600:
        notify.notify(
            "Harness loop waiting",
            f"Usage limit; waiting until {until:%H:%M}",
            limits.notify,
        )

    def tick(remaining: int) -> None:
        session_view.write_live(
            root,
            {
                "pid": os.getpid(),
                "change": change_id,
                "step": "waiting",
                "waiting_until": until.isoformat(),
                "remaining_s": remaining,
                "updated": common.now_utc(),
                "summary": progress(root, change_id),
            },
        )

    waiting.sleep(wait, tick)
    plan.record(wait)
    summary.waited_s = plan.waited_s
    return wait


def run_loop(root: Path, cfg: common.Config, limits: Limits, dry_run: bool) -> Summary:
    summary = Summary()
    change_id = common.current_branch(root)[len(cfg.branch_prefix) :]  # type: ignore[index]
    attempts = read_attempts(root)
    plan = waiting.WaitPlan(max_wait_s=limits.max_wait_s)
    stall = 0
    while True:
        # Nothing left is reported first, even when the session limit is reached (change 0004).
        role, feature = choose(root, cfg, change_id)
        resume = resumable(root, change_id)
        if resume is not None:
            pending = common.features_by_id(common.load_features(root))[str(resume["feature"])]
            marker = initializer_feature(common.load_features(root), cfg)
            role = "initializer" if marker and marker["id"] == pending["id"] else "coding"
            feature = pending
        if feature is None:
            summary.stop_reason, summary.next_action = why_nothing(root, change_id)
            return summary
        green, red = regression_gate(root, cfg)
        questions = common.open_questions(root)
        if not green and questions:
            ids = ", ".join(q.id for q in questions)
            summary.stop_reason = "red_regression_with_open_question"
            summary.next_action = (
                f"the regression is red ({red}) and {ids} {'is' if len(questions) == 1 else 'are'} "
                "open; answer the question(s) in harness/questions.md and get the regression green "
                "(verify_feature.py --regression), then run the loop again"
            )
            return summary
        if summary.sessions >= limits.max_sessions:
            summary.stop_reason, summary.next_action = (
                "max_sessions",
                "review progress.md, then run the loop again",
            )
            return summary
        if limits.max_cost_usd is not None and summary.cost_usd >= limits.max_cost_usd:
            summary.stop_reason, summary.next_action = (
                "cost_budget",
                "review the sessions; raise MAX_COST_USD to continue",
            )
            return summary
        if stall >= limits.stall_limit:
            summary.stop_reason, summary.next_action = (
                "stall_limit",
                "read harness/logs/sessions.jsonl and progress.md to see why no feature passed",
            )
            return summary
        if attempts.get(feature["id"], 0) >= limits.max_attempts:
            qid = block_feature(root, change_id, feature, attempts[feature["id"]])
            summary.blocked.append(f"{feature['id']} ({qid})")
            attempts.pop(feature["id"], None)
            write_attempts(root, attempts)
            continue
        attempt = attempts.get(feature["id"], 0) + 1
        prompt = session_prompt(role, feature, change_id, attempt, resume, None if green else red)
        if dry_run:
            print(f"[dry run] session {summary.sessions + 1}: role {role}, feature {feature['id']}")
            summary.stop_reason, summary.next_action = "dry_run", "run without --dry-run"
            return summary
        number = summary.sessions + summary.usage_limits + 1
        print(
            f"--> session {number}: {role} on {feature['id']} {feature['title']} (attempt {attempt})",
            flush=True,
        )
        view = session_view.LiveView(
            root,
            session=number,
            role=role,
            feature=feature["id"],
            area=session_view.area_of(feature),
            change=change_id,
            silence_warn_s=limits.silence_warn_s,
            summary=progress(root, change_id),
        )
        start = common.now_utc()
        try:
            result = agent_session.run(
                root,
                cfg,
                role,
                prompt,
                max_turns=limits.max_turns,
                timeout_s=limits.session_timeout_s,
                view=view,
            )
        finally:
            view.close()
        end = common.now_utc()
        status = common.features_by_id(common.load_features(root))[feature["id"]]["status"]
        passed = status == "done"
        clean = common.is_clean(root)
        limited = result.usage_limit is not None and not passed
        record: dict[str, Any] = {
            "start": start,
            "end": end,
            "role": role,
            "feature": feature["id"],
            "change": change_id,
            "attempt": attempt,
            "session_id": result.session_id,
            "model": result.model,
            "exit_code": result.exit_code,
            "turns": result.turns,
            "cost_usd": result.cost_usd,
            "subtype": result.subtype,
            "is_error": result.is_error,
            "error": result.error,
            "verify": "interrupted" if limited else ("passed" if passed else "failed"),
            "clean_tree": clean,
            "hook_blocks": agent_session.hook_blocks_since(root, start),
            "stop_reason": "usage_limit"
            if limited
            else (result.subtype or ("error" if not result.ok else "end_turn")),
        }
        summary.cost_usd += result.cost_usd or 0.0
        if limited:
            assert result.usage_limit is not None
            # A usage limit is not the feature's fault: no attempt, no stall, no block (0008).
            at = waiting.now()
            preview = waiting.WaitPlan(
                max_wait_s=plan.max_wait_s,
                waited_s=plan.waited_s,
                without_reset=plan.without_reset,
            ).next_wait(result.usage_limit, at)[0]
            record.update(agent_session.limit_fields(root, result, preview, limited=True))
            agent_session.log_session(root, record)
            print(f"    interrupted by the usage limit: {result.usage_limit.text}", flush=True)
            if wait_for_reset(root, limits, plan, summary, result.usage_limit, change_id) is None:
                summary.stop_reason = "usage_limit"
                summary.next_action = (
                    f"run the loop again after the limit resets ({summary.resets_at})"
                    if summary.resets_at
                    else "run the loop again after the limit resets"
                )
                return summary
            continue
        record.update(agent_session.limit_fields(root, result, None, limited=False))
        agent_session.log_session(root, record)
        summary.sessions += 1
        plan.session_ok()
        if passed:
            summary.passed.append(feature["id"])
            attempts.pop(feature["id"], None)
            stall = 0
        else:
            attempts[feature["id"]] = attempt
            stall += 1
            oversized = diff_cap_failure(root, feature["id"], start) if clean else None
            if oversized is not None:
                qid = block_for_split(root, change_id, feature, oversized)
                if qid is not None:
                    summary.blocked.append(f"{feature['id']} ({qid}, split)")
                attempts.pop(feature["id"], None)
        write_attempts(root, attempts)
        print(
            f"    {feature['id']} {'passed' if passed else 'not passing'}; turns {result.turns}; "
            f"cost {result.cost_usd}; {progress_line(change_id, progress(root, change_id))}",
            flush=True,
        )
        if not clean:
            summary.stop_reason, summary.next_action = (
                "dirty_tree",
                "inspect git status; the session left uncommitted changes",
            )
            return summary


def print_summary(summary: Summary) -> None:
    print("\nLoop summary")
    print(f"  sessions:        {summary.sessions}")
    print(f"  features passed: {', '.join(summary.passed) or 'none'}")
    if summary.blocked:
        print(f"  blocked:         {', '.join(summary.blocked)}")
    print(f"  cost (estimate): ${summary.cost_usd:.2f}")
    if summary.usage_limits:
        print(
            f"  usage limits:    {summary.usage_limits}, waited {waiting.format_duration(summary.waited_s)}"
        )
    print(f"  stopped because: {summary.stop_reason}")
    print(f"  next action:     {summary.next_action}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="run_agent_loop.py", description="Unattended coding loop for the current change."
    )
    parser.add_argument("--max-sessions", dest="max_sessions", type=int)
    parser.add_argument("--max-turns", dest="max_turns", type=int)
    parser.add_argument("--stall-limit", dest="stall_limit", type=int)
    parser.add_argument("--max-attempts", dest="max_attempts", type=int)
    parser.add_argument("--max-cost-usd", dest="max_cost_usd", type=float)
    parser.add_argument("--dry-run", action="store_true", help="show the first session and stop")
    args = parser.parse_args(argv)

    agent_session.refuse_inside_claude_code("run_agent_loop.py")
    root = common.find_root()
    cfg = common.load_config(root)
    branch = common.current_branch(root)
    if branch == cfg.main_branch:
        raise common.UsageError("the loop never runs on main; switch to the change branch")
    change = common.change_for_branch(root, branch, cfg.branch_prefix)
    if change is None:
        raise common.UsageError(
            f"{branch} is not a change branch (change/NNNN-<slug> with a changes/ folder)"
        )
    record = common.approval(root, change.id)
    if not record["gate2"] or record["final"]:
        raise common.UsageError(
            f"{change.id} has no gate 2 in {common.APPROVALS} (or is final); the loop builds approved changes only"
        )
    if not common.is_clean(root) and resumable(root, change.id) is None:
        raise common.UsageError("the working tree is not clean; commit or stash first")
    limits = load_limits(cfg, args)
    try:
        with loop_lock(root):
            summary = run_loop(root, cfg, limits, args.dry_run)
    except KeyboardInterrupt:
        summary = Summary(
            stop_reason="interrupted", next_action="check git status, then run the loop again"
        )
    session_view.clear_live(root)
    print_summary(summary)
    if summary.stop_reason != "dry_run":
        notify.notify(
            "Harness loop stopped",
            f"{change.id}: {summary.stop_reason}; {summary.next_action}",
            limits.notify,
        )
    return common.EXIT_OK if summary.stop_reason == "change_complete" else common.EXIT_FAILED


if __name__ == "__main__":
    sys.exit(common.run_main(main))
