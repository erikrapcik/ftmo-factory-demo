"""The developer's view of a change: where it stands and the one next step (harness 2.1.0).

Usage (read only unless noted; the /h: commands in .claude/commands/h/ run these):
  flow.py status              state of the current change, last line `Next: <command>`
  flow.py next                only the `Next:` line
  flow.py proposal            gate 1 pack: files to read, planner's questions, checklist
  flow.py spec                gate 2 pack: requirements, acceptance tests, config/, review,
                              validate, checklist
  flow.py approve             what the next approval records and the exact command for it
  flow.py build               the exact command that starts the coding loop again
  flow.py plan                the exact command that starts (or continues) the planner
  flow.py questions           open questions in harness/questions.md
  flow.py answer Q-NNN TEXT   owner only: record the answer, set it answered, set the features
                              it blocked back to todo, commit
  flow.py pr                  after close: the PR text (harness/state/pr-NNNN.md) and the exact
                              push and `gh pr create` commands
  flow.py merged              the exact mark-merged command

Before a project is set up, every view says so instead: outside a git repository or without a
first commit `Next: ./init.sh --bootstrap`, without .venv `Next: ./init.sh` (the scripts need
only the standard library; harness/bin/py runs them on another Python 3.12+ meanwhile).

`Next:` is derived from the branch, harness/approvals.json, proposal.md, feature_list.json,
the questions, the planner session log and the live state, never from judgment
(docs/developer-guide.md lists every state). Commands with an effect are printed, not run:
the /h: command runs them through a permission rule that asks the owner first.

Exit codes: 0 ok (also when the state allows no action: the text says so), 2 usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common
import session_view

PY = ".venv/bin/python"
CHECKLISTS = "changes/_templates/gate-checklists.md"
FINAL = ("merged", "rejected", "withdrawn")


@dataclass(frozen=True)
class Step:
    command: str
    why: str


@dataclass
class State:
    root: Path
    cfg: common.Config
    branch: str | None
    change: common.Change | None
    record: dict[str, object]


def load_state(root: Path) -> State:
    cfg = common.load_config(root)
    branch = common.current_branch(root)
    change = common.change_for_branch(root, branch, cfg.branch_prefix)
    record = common.approval(root, change.id) if change else {}
    return State(root, cfg, branch, change, record)


def open_change_branches(state: State) -> list[tuple[str, str]]:
    """(branch, status) of every local change branch whose change is not final."""
    prefix = state.cfg.branch_prefix
    out = common.git(
        state.root,
        "branch",
        "--list",
        f"{prefix}*",
        "--format=%(refname:short)",
        check=False,
    )
    found: list[tuple[str, str]] = []
    for branch in sorted(line.strip() for line in out.splitlines() if line.strip()):
        change_id = branch[len(prefix) :]
        text = common.show_file(state.root, branch, f"changes/{change_id}/proposal.md")
        if text is None:
            continue
        status = str(common.parse_front_matter(text)[0].get("status"))
        if status not in FINAL:
            found.append((branch, status))
    return found


def change_features(root: Path, change_id: str) -> list[dict[str, object]]:
    return [
        f
        for f in common.load_features(root)["features"]
        if f["change"] == change_id and f["status"] not in ("idea", "dropped", "retired")
    ]


def running_session(root: Path) -> dict[str, object] | None:
    live = session_view.read_live(root)
    if not live:
        return None
    pid = live.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        return live
    return live


def planner_unfinished(root: Path, change_id: str) -> bool:
    plan = common.load_harness_module("plan")
    return plan.unfinished_record(root, change_id) is not None


def planner_ran(root: Path, change_id: str) -> bool:
    plan = common.load_harness_module("plan")
    return plan.last_planner_record(root, change_id) is not None


def proposal_written(root: Path, change: common.Change) -> bool:
    """Whether the Why section differs from the template's placeholder."""

    def why(text: str) -> str:
        section = common.level2_sections(text).get("Why", "")
        return re.sub(r"<!--.*?-->", "", section, flags=re.S).strip()

    template = root / "changes/_templates/proposal.md"
    placeholder = (
        why(common.parse_front_matter(template.read_text(encoding="utf-8"))[1])
        if template.exists()
        else ""
    )
    current = why(change.body)
    return bool(current) and current != placeholder


def gate_due(state: State) -> int | None:
    """The gate the owner can approve now, or None."""
    change, record = state.change, state.record
    if change is None or record.get("final") or record.get("gate2"):
        return None
    if change.status == "draft" and change.cls in ("major", "harness") and not record.get("gate1"):
        return 1
    if change.status == "ready-for-gate-2":
        return 2
    return None


def setup_step(root: Path | None) -> Step | None:
    """The setup step a project still needs before the change flow applies, or None."""
    if root is None:
        return Step(
            "./init.sh --bootstrap",
            "this folder is not a git repository yet (copied without --trust, so Copier ran no "
            "setup); --bootstrap runs git init, the first commit, ./init.sh and the owner's "
            "adoption in one step",
        )
    if common.head_commit(root) is None:
        return Step(
            "./init.sh --bootstrap",
            "the repository has no commit yet; --bootstrap makes the first commit, runs "
            "./init.sh and the owner's adoption in one step",
        )
    python = Path(str(common.load_config(root).get("python")))
    if not (python if python.is_absolute() else root / python).exists():
        return Step(
            "./init.sh",
            f"{python} is missing: ./init.sh installs Python through uv, creates .venv and "
            f"the git hooks (this view ran on {sys.executable})",
        )
    return None


def render_setup(root: Path | None, step: Step) -> list[str]:
    return [
        f"Project: {root or Path.cwd()}",
        "Setup: not finished; the change flow starts after it",
        f"Why: {step.why}",
        f"Next: {step.command}",
    ]


def next_step(state: State) -> Step:
    root, change, record = state.root, state.change, state.record
    if change is None:
        active = open_change_branches(state)
        if active:
            branch, status = active[-1]
            return Step(f"git switch {branch}", f"{branch} is {status}; its work happens there")
        return Step(
            "/h:new <slug> <request in plain words, or a path to a brief>",
            "no open change",
        )
    if record.get("final") or change.status in FINAL:
        return Step(f"git switch {state.cfg.main_branch}", f"{change.id} is {change.status}")
    live = running_session(root)
    if live:
        return Step(
            "/h:status",
            f"a {live.get('role') or 'harness'} session is running; watch its window, "
            "then ask again",
        )
    if common.open_questions(root):
        return Step("/h:questions", "open questions wait for the owner's answer")
    if record.get("implemented") or change.status == "implemented":
        return Step("/h:merged", "implemented; push, open the PR (/h:close shows how), merge it")
    if record.get("gate2"):
        features = change_features(root, change.id)
        if all(f["status"] == "done" for f in features):
            return Step("/h:close", "every feature of the change is done")
        if all(f["status"] in ("done", "blocked") for f in features):
            return Step("/h:questions", "the remaining features are blocked")
        return Step("/h:build", "gate 2 is approved and features are left to build")
    if planner_unfinished(root, change.id):
        return Step("/h:plan", "the last planner session ended unfinished; continue it")
    gate = gate_due(state)
    if gate == 1:
        if not proposal_written(root, change) and not planner_ran(root, change.id):
            return Step("/h:plan", "the proposal is not written yet (planner draft mode)")
        return Step("/h:proposal", "gate 1: review the proposal, then /h:approve")
    if gate == 2:
        return Step("/h:spec", "gate 2: review the exact behavior, then /h:approve")
    return Step("/h:plan", f"{change.id} is {change.status}; the planner details it")


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


def checklist(root: Path, gate: int) -> list[str]:
    path = root / CHECKLISTS
    if not path.exists():
        return [f"(missing {CHECKLISTS})"]
    sections = common.level2_sections(path.read_text(encoding="utf-8"))
    body = next((v for k, v in sections.items() if k.startswith(f"Gate {gate}")), "")
    return [line for line in body.strip().splitlines() if line.strip()]


def base(state: State) -> str | None:
    return common.merge_base(state.root, state.cfg.main_branch)


def changed(state: State, prefix: str, added_only: bool = False) -> list[str]:
    rev = base(state)
    if rev is None:
        return []
    args = ["diff", "--name-only"] + (["--diff-filter=A"] if added_only else []) + [rev, "--"]
    out = common.git(state.root, *args, prefix, check=False)
    return [line for line in out.splitlines() if line.strip()]


def questions_for(root: Path) -> list[common.Question]:
    return common.open_questions(root)


def render_status(state: State) -> list[str]:
    change = state.change
    out = [f"Branch: {state.branch or '-'}"]
    if change is None:
        out.append("Change: none on this branch")
        for branch, status in open_change_branches(state):
            out.append(f"  open: {branch} ({status})")
    else:
        r = state.record
        out.append(f"Change: {change.id} ({change.cls}, {change.status})")
        gates = [
            f"gate 1 {r.get('gate1') or '-'}" if change.cls in ("major", "harness") else "",
            f"gate 2 {r.get('gate2') or '-'}",
            f"implemented {r.get('implemented') or '-'}",
        ]
        out.append("Gates: " + ", ".join(g for g in gates if g))
        features = change_features(state.root, change.id)
        if features:
            done = sum(1 for f in features if f["status"] == "done")
            blocked = [str(f["id"]) for f in features if f["status"] == "blocked"]
            out.append(
                f"Features: {done}/{len(features)} done"
                + (f", blocked {', '.join(blocked)}" if blocked else "")
            )
        live = running_session(state.root)
        if live:
            out.append(f"Running: {live.get('role')} session {live.get('session') or ''}".rstrip())
    questions = questions_for(state.root)
    if questions:
        out.append("Open questions: " + ", ".join(q.id for q in questions))
    step = next_step(state)
    out += [f"Why: {step.why}", f"Next: {step.command}"]
    return out


def require_change(state: State) -> common.Change:
    if state.change is None:
        raise common.UsageError(f"Not on a change branch.\nNext: {next_step(state).command}")
    return state.change


def render_proposal(state: State) -> list[str]:
    change = require_change(state)
    folder = f"changes/{change.id}"
    out = [f"Gate 1 review: {change.id} ({change.cls}, {change.status})", "", "Read:"]
    for name in ("brief.md", "proposal.md", "design.md"):
        if (change.dir / name).exists():
            out.append(f"  {folder}/{name}")
    for adr in changed(state, "docs/adr/", added_only=True):
        out.append(f"  {adr} (new ADR)")
    out += ["", "Planner's open questions (proposal.md, Open questions):"]
    section = common.level2_sections(change.body).get("Open questions", "")
    lines = [line for line in re.sub(r"<!--.*?-->", "", section, flags=re.S).splitlines()]
    lines = [line for line in lines if line.strip()]
    out += [f"  {line}" for line in lines] or ["  none"]
    questions = questions_for(state.root)
    if questions:
        out.append("Open questions in harness/questions.md: " + ", ".join(q.id for q in questions))
    out += ["", "Checklist:", *checklist(state.root, 1), ""]
    gate = gate_due(state)
    out.append("Next: /h:approve" if gate == 1 else f"Next: {next_step(state).command}")
    return out


def render_spec(state: State) -> list[str]:
    change = require_change(state)
    changes_mod = common.load_harness_module("change")
    result = changes_mod.validate(state.root, state.cfg, change)
    out = [f"Gate 2 review: {change.id} ({change.cls}, {change.status})", ""]
    out.append("Requirements (diff of specs/ against main):")
    out += [f"  {req} {impact}" for req, impact in result.diff.items()] or ["  none"]
    out += ["", "Acceptance tests for these requirements:"]
    wanted = set(result.diff)
    tests = [t for t in common.scan_markers(state.root) if wanted & set(t.reqs)]
    out += [f"  {t.node_id}  [{', '.join(t.reqs)}]" for t in tests] or ["  none"]
    features = change_features(state.root, change.id)
    out += ["", "Features:"]
    out += [f"  {f['id']} {f['title']} ({f['status']})" for f in features] or ["  none"]
    out += ["", "Changes in config/:"]
    out += [f"  {path}" for path in changed(state, "config/")] or ["  none"]
    out += ["", f"Reviewer findings (changes/{change.id}/review.md):"]
    review = change.dir / "review.md"
    sections = common.level2_sections(review.read_text(encoding="utf-8")) if review.exists() else {}
    gate_sections = [(k, v) for k, v in sections.items() if k.startswith("Gate")]
    if gate_sections:
        title, body = gate_sections[-1]
        out.append(f"  {title}")
        out += [f"  {line}" for line in body.strip().splitlines() if line.strip()]
    else:
        out.append("  none recorded")
    out += ["", f"validate {change.id}: {'ok' if result.ok else 'FAILED'}"]
    out += [f"  error: {e}" for e in result.errors] + [f"  warning: {w}" for w in result.warnings]
    out += ["", "Checklist:", *checklist(state.root, 2), ""]
    gate = gate_due(state)
    out.append("Next: /h:approve" if gate == 2 else f"Next: {next_step(state).command}")
    return out


def owner_note() -> list[str]:
    if common.current_role() == "owner":
        return []
    return ["This session is not owner: quit and start Claude Code as `HARNESS_ROLE=owner claude`."]


def render_approve(state: State) -> tuple[list[str], int]:
    change = require_change(state)
    gate = gate_due(state)
    if gate is None:
        return [
            f"Nothing to approve: {change.id} is {change.status}.",
            f"Next: {next_step(state).command}",
        ], common.EXIT_FAILED
    starts = {
        1: "the planner in detail mode (specs, features, acceptance tests), in a new Terminal window",
        2: "the coding loop and a status window, each in a new Terminal window",
    }[gate]
    review = "/h:proposal" if gate == 1 else "/h:spec"
    out = [
        f"Approve gate {gate} of {change.id} ({change.cls}): {change.front.get('title')}",
        f"What you approve is what {review} showed; the decision is recorded in "
        f"{common.APPROVALS}, protected files are re-locked and committed.",
        f"Then it starts {starts}.",
        *owner_note(),
        f"Run: {PY} harness/change.py approve {change.number} --gate {gate}",
    ]
    return out, common.EXIT_OK


def render_launch(state: State, step: str) -> tuple[list[str], int]:
    change = require_change(state)
    nxt = next_step(state)
    expected = {"build": "/h:build", "plan": "/h:plan"}[step]
    if nxt.command != expected:
        return [f"Not now: {nxt.why}.", f"Next: {nxt.command}"], common.EXIT_FAILED
    return [
        f"{change.id}: {nxt.why}.",
        *owner_note(),
        f"Run: {PY} harness/launch.py {step}",
    ], common.EXIT_OK


def render_questions(root: Path) -> list[str]:
    questions = questions_for(root)
    if not questions:
        return ["No open questions."]
    out: list[str] = []
    for q in questions:
        out += [q.text, ""]
    out.append(f"Answer with: /h:answer {questions[0].id} <your answer>")
    return out


def answer(root: Path, qid: str, text: str) -> list[str]:
    common.require_owner("flow.py answer")
    if not re.fullmatch(r"Q-\d{3,}", qid):
        raise common.UsageError(f"{qid} is not a question ID (Q-NNN)")
    if not text.strip():
        raise common.UsageError("the answer is empty")
    path = root / common.QUESTIONS
    content = path.read_text(encoding="utf-8")
    match = re.search(rf"(?ms)^## {re.escape(qid)}:.*?(?=^## Q-\d{{3,}}:|\Z)", content)
    if not match:
        raise common.UsageError(f"{qid} is not in {common.QUESTIONS}")
    block = match.group(0)
    if not re.search(r"(?m)^- Status: open\s*$", block):
        raise common.UsageError(f"{qid} is not open")
    dirty = [f for f in common.dirty_files(root) if f != common.QUESTIONS]
    if dirty:
        raise common.UsageError("the working tree is not clean; commit first")
    one_line = " ".join(text.split())
    new = re.sub(r"(?m)^- Status: open\s*$", "- Status: answered", block, count=1)
    if re.search(r"(?m)^- Owner answer:[ \t]*$", new):
        new = re.sub(
            r"(?m)^- Owner answer:[ \t]*$",
            lambda _: f"- Owner answer: {one_line} ({common.today()})",
            new,
            count=1,
        )
    else:
        new = new.rstrip("\n") + f"\n- Owner answer: {one_line} ({common.today()})\n"
    if not new.endswith("\n"):
        new += "\n"
    path.write_text(content[: match.start()] + new + content[match.end() :], encoding="utf-8")
    document = common.load_features(root)
    unblocked = [f for f in document["features"] if f.get("blocked_by") == qid]
    for item in unblocked:
        item["blocked_by"] = None
        if item["status"] == "blocked":
            item["status"] = "todo"
    if unblocked:
        common.save_features(root, document)
    state = load_state(root)
    prefix = state.change.number if state.change else "harness"
    common.git(root, "add", common.QUESTIONS, common.FEATURE_LIST)
    common.git(
        root,
        "commit",
        "-q",
        "-m",
        f"{prefix}: answer {qid}",
        "-m",
        "Harness-Role: owner",
    )
    freed = ", ".join(str(f["id"]) for f in unblocked)
    return [
        f"{qid} answered and committed." + (f" Unblocked: {freed}." if freed else ""),
        f"Next: {next_step(load_state(root)).command}",
    ]


def render_pr(state: State) -> tuple[list[str], int]:
    change = require_change(state)
    if not (state.record.get("implemented") or change.status == "implemented"):
        return [
            f"{change.id} is {change.status}; close it first.",
            *owner_note(),
            f"Run: {PY} harness/change.py close {change.number}",
        ], common.EXIT_FAILED
    changes_mod = common.load_harness_module("change")
    features = change_features(state.root, change.id)
    text = changes_mod.pr_description(state.root, change, features)
    target = state.root / "harness/state" / f"pr-{change.number}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\n", encoding="utf-8")
    branch = f"{state.cfg.branch_prefix}{change.id}"
    title = f"{change.id}: {change.front.get('title')}"
    return [
        text,
        "",
        f"PR text saved to {target.relative_to(state.root).as_posix()}.",
        "Run these yourself (pushing is never done by an agent):",
        f"  git push -u origin {branch}",
        f"  gh pr create --base {state.cfg.main_branch} --head {branch} "
        f"--title '{title}' --body-file {target.relative_to(state.root).as_posix()}",
        "After the PR is merged: /h:merged",
    ], common.EXIT_OK


def render_merged(state: State) -> tuple[list[str], int]:
    change = require_change(state)
    if not state.record.get("implemented"):
        return [
            f"{change.id} is not implemented yet.",
            f"Next: {next_step(state).command}",
        ], common.EXIT_FAILED
    return [
        f"Mark {change.id} merged (only after the PR is merged): the final status is recorded and "
        f"committed on {state.cfg.branch_prefix}{change.id}.",
        *owner_note(),
        f"Run: {PY} harness/change.py mark-merged {change.number}",
    ], common.EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flow.py", description="Where a change stands.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in (
        "status",
        "next",
        "proposal",
        "spec",
        "approve",
        "build",
        "plan",
        "questions",
        "pr",
        "merged",
    ):
        sub.add_parser(name)
    p_answer = sub.add_parser("answer")
    p_answer.add_argument("qid")
    p_answer.add_argument("text", nargs="+")
    args = parser.parse_args(argv)
    try:
        root: Path | None = common.find_root()
    except common.UsageError:
        root = None  # not inside a git repository
    setup = setup_step(root)
    if setup is not None:
        lines = render_setup(root, setup)
        if args.command == "answer":
            raise common.UsageError("\n".join(lines))
        print("\n".join(lines))  # every view explains the setup step and exits 0
        return common.EXIT_OK
    assert root is not None
    try:
        return run(root, args)
    except common.UsageError as exc:
        if args.command == "answer":
            raise
        print(str(exc))  # a view explains why it does not apply, and exits 0 for the /h: command
        return common.EXIT_OK


def run(root: Path, args: argparse.Namespace) -> int:
    state = load_state(root)
    code = common.EXIT_OK
    if args.command == "status":
        lines = render_status(state)
    elif args.command == "next":
        lines = [f"Next: {next_step(state).command}"]
    elif args.command == "proposal":
        lines = render_proposal(state)
    elif args.command == "spec":
        lines = render_spec(state)
    elif args.command == "approve":
        lines, code = render_approve(state)
    elif args.command in ("build", "plan"):
        lines, code = render_launch(state, args.command)
    elif args.command == "questions":
        lines = render_questions(root)
    elif args.command == "answer":
        lines = answer(root, args.qid, " ".join(args.text))
    elif args.command == "pr":
        lines, code = render_pr(state)
    else:
        lines, code = render_merged(state)
    print("\n".join(lines))
    # Views always exit 0 so a /h: command shows them; "Run:" lines carry the decision.
    return common.EXIT_OK if args.command != "answer" else code


if __name__ == "__main__":
    sys.exit(common.run_main(main))
