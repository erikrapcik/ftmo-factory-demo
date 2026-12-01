"""Change lifecycle CLI (changes/README.md, ADR 0005).

Usage:
  change.py new <slug> --class fix|minor|major|harness [--from-idea F0xx ...]
                [--brief TEXT|PATH] [--no-start]
  change.py list [--status STATUS] [--json]
  change.py show NNNN
  change.py validate [NNNN] [--json]
  change.py ready NNNN                     planner: validate, then status ready-for-gate-2
  change.py approve NNNN --gate 1|2 [--no-start]   owner only
  change.py close NNNN                     all features done, trace and check_all green
  change.py mark-merged NNNN               owner only, last commit on the change branch
  change.py reject NNNN --reason TEXT      owner only
  change.py withdraw NNNN --reason TEXT    owner only

Starting the next step (harness 2.1.0, harness/launch.py): `new` with a brief writes it to
changes/NNNN-slug/brief.md and starts the planner (draft mode for major and harness, detail
mode for fix and minor); `approve --gate 1` starts the planner in detail mode; `approve --gate
2` starts the coding loop and a status window. `--no-start` or `[tool.harness] auto_start =
false` only prints the command. The decision is recorded and committed first; a failed start
never undoes it.

Exit codes: 0 ok, 1 validation or check failed, 2 usage error or blocked.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import architecture
import common

COMMON_SECTIONS = (
    "Why",
    "Outcome",
    "Scope",
    "Out of scope",
    "Behavior examples",
    "Spec impact",
    "Open questions",
)
EXTENDED_SECTIONS = ("Invariants and risks touched", "Alternatives considered", "Size estimate")
DESIGN_SECTIONS = ("Architecture", "Data", "Interfaces", "Migration", "Rollout and rollback")
IMPACTS = ("ADDED", "MODIFIED", "REMOVED", "CLARIFIED")
HARNESS_PATHS = ("harness/**", ".claude/**", ".github/**", "init.sh", "CLAUDE.md", "README.md")
ORDER = {status: index for index, status in enumerate(common.CHANGE_STATUSES)}


def required_sections(cls: str) -> tuple[str, ...]:
    return COMMON_SECTIONS if cls == "fix" else COMMON_SECTIONS + EXTENDED_SECTIONS


# ---------------------------------------------------------------------------
# Spec diff
# ---------------------------------------------------------------------------


def classify(old: common.Requirement, new: common.Requirement) -> str | None:
    if old.normalized() == new.normalized():
        return None
    same_core = (
        " ".join(old.title.split()) == " ".join(new.title.split())
        and " ".join(old.statement.split()) == " ".join(new.statement.split())
        and " ".join(old.details.split()) == " ".join(new.details.split())
    )
    old_scenarios = set(old.scenarios)
    if same_core and old_scenarios < set(new.scenarios):
        return "CLARIFIED"
    return "MODIFIED"


def spec_diff(old: common.SpecIndex, new: common.SpecIndex) -> dict[str, str]:
    diff: dict[str, str] = {}
    for req_id, req in new.requirements.items():
        before = old.requirements.get(req_id)
        if before is None:
            diff[req_id] = "ADDED"
        else:
            impact = classify(before, req)
            if impact:
                diff[req_id] = impact
    for req_id in old.requirements:
        if req_id not in new.requirements:
            diff[req_id] = "REMOVED"
    return dict(sorted(diff.items()))


def impact_table(change: common.Change) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    table: dict[str, str] = {}
    section = common.level2_sections(change.body).get("Spec impact", "")
    for row in common.markdown_table_rows(section):
        if not any(row):
            continue
        if len(row) < 3:
            errors.append(f"Spec impact row {row} needs | REQ | Impact | Summary |")
            continue
        req_id, impact = row[0].strip("` "), row[1].upper()
        if not common.REQ_ID_RE.match(req_id):
            errors.append(f"Spec impact: {req_id!r} is not a requirement ID")
            continue
        if impact not in IMPACTS:
            errors.append(
                f"Spec impact: {req_id} has impact {row[1]!r}; use one of {', '.join(IMPACTS)}"
            )
            continue
        if req_id in table:
            errors.append(f"Spec impact lists {req_id} twice")
        table[req_id] = impact
    return table, errors


def runtime_dependencies(text: str | None) -> set[str]:
    if not text:
        return set()
    deps = tomllib.loads(text).get("project", {}).get("dependencies", [])
    return {re.split(r"[ <>=!~;\[]", dep, maxsplit=1)[0].lower() for dep in deps}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


@dataclass
class Validation:
    change: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diff: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _section_empty(content: str) -> bool:
    stripped = re.sub(r"(?s)<!--.*?-->", "", content).strip()
    return not stripped


def record_errors(root: Path, change: common.Change) -> list[str]:
    """proposal.md status and gate timestamps must agree with harness/approvals.json."""
    record = common.approval(root, change.id)
    status = change.status
    errors: list[str] = []
    if change.front.get("retroactive") is True or record["retroactive"]:
        if not (change.front.get("retroactive") is True and record["retroactive"]):
            errors.append("retroactive must be set in both proposal.md and harness/approvals.json")
        if record["final"] and status != record["final"]:
            errors.append(
                f"status {status} disagrees with harness/approvals.json final {record['final']}"
            )
        return errors
    if record["implemented"] and change.front.get("implemented_at") != record["implemented"]:
        errors.append(
            "implemented_at disagrees with harness/approvals.json; only change.py close records it"
        )
    for gate in ("gate1", "gate2"):
        written = change.front.get(f"{gate}_approved_at")
        if (written or None) != (record[gate] or None):
            errors.append(
                f"{gate}_approved_at {written!r} disagrees with harness/approvals.json ({record[gate]!r}); "
                "only change.py approve records gates"
            )
    if record["final"]:
        allowed: tuple[str, ...] = (str(record["final"]),)
    elif record["implemented"]:
        allowed = ("implemented",)
    elif record["gate2"]:
        allowed = ("approved",)
    elif record["gate1"]:
        allowed = ("proposal-approved", "ready-for-gate-2")
    elif change.cls in ("major", "harness"):
        allowed = ("draft",)
    else:
        allowed = ("draft", "ready-for-gate-2")
    if status not in allowed:
        errors.append(
            f"status {status} disagrees with harness/approvals.json (allowed: {', '.join(allowed)}); "
            "the record is the source of truth for gates"
        )
    return errors


def validate(root: Path, cfg: common.Config, change: common.Change) -> Validation:
    import jsonschema

    result = Validation(change.id)
    errors = result.errors
    schema = common.read_json(common.HARNESS_DIR / "schemas/change.schema.json")
    for error in jsonschema.Draft202012Validator(schema).iter_errors(change.front):
        path = "/".join(str(p) for p in error.absolute_path) or "<front matter>"
        errors.append(f"proposal.md {path}: {error.message}")
    if change.front.get("id") != change.id:
        errors.append(
            f"proposal.md id {change.front.get('id')!r} does not match folder {change.id}"
        )
    if errors:
        return result
    errors.extend(record_errors(root, change))

    sections = common.level2_sections(change.body)
    for name in required_sections(change.cls):
        if name not in sections:
            errors.append(f"proposal.md is missing section '## {name}' (required for {change.cls})")
        elif name != "Spec impact" and _section_empty(sections[name]):
            errors.append(f"proposal.md section '## {name}' is empty")
    if change.cls in ("major", "harness"):
        design = change.dir / "design.md"
        if not design.exists():
            errors.append(f"design.md is required for class {change.cls}")
        else:
            design_sections = common.level2_sections(design.read_text(encoding="utf-8"))
            for name in DESIGN_SECTIONS:
                if _section_empty(design_sections.get(name, "")):
                    errors.append(f"design.md section '## {name}' is missing or empty")

    if change.front.get("retroactive") is True:
        if change.number != "0000":
            errors.append("only change 0000 may be retroactive")
        return result

    base = common.merge_base(root, cfg.main_branch)
    if base is None:
        errors.append(f"no merge base with {cfg.main_branch}; cannot compare the change")
        return result

    new_index = common.load_specs(root)
    old_index = common.load_specs_at(root, base)
    errors.extend(new_index.errors)
    diff = spec_diff(old_index, new_index)
    result.diff = diff
    table, table_errors = impact_table(change)
    errors.extend(table_errors)
    for req_id, impact in diff.items():
        listed = table.get(req_id)
        if listed is None:
            errors.append(f"{req_id} was {impact} in specs/ but is not in the Spec impact table")
        elif listed != impact:
            errors.append(f"{req_id} is listed as {listed} but the diff shows {impact}")
    for req_id, impact in table.items():
        if req_id not in diff:
            errors.append(f"Spec impact lists {req_id} as {impact} but specs/ shows no such change")

    retired = common.retired_ids(root)
    for req_id, impact in diff.items():
        if impact == "REMOVED" and retired.get(req_id) != change.id:
            errors.append(
                f"{req_id} was removed; add it to specs/_retired.md with change {change.id}"
            )
    for req_id in new_index.requirements:
        if req_id in retired:
            errors.append(f"{req_id} is retired and must not be reused")

    changed = common.changed_files(root, base)
    impacted_areas = {req_id.split("-")[1] for req_id in diff}
    base_areas = {
        str(spec.front.get("area"))
        for spec in old_index.files
        if spec.front.get("status") == "active"
    }
    added_or_modified = [r for r, i in diff.items() if i in ("ADDED", "MODIFIED")]
    new_adrs = [
        name
        for name in changed
        if re.fullmatch(r"docs/adr/\d{4}-.+\.md", name)
        and common.show_file(root, base, name) is None
    ]
    deps_added = runtime_dependencies(
        (root / "pyproject.toml").read_text(encoding="utf-8")
        if (root / "pyproject.toml").exists()
        else None
    ) - runtime_dependencies(common.show_file(root, base, "pyproject.toml"))
    cls = change.cls

    def under(reason: str) -> None:
        errors.append(f"under-classified as {cls}: {reason}; use class major (or harness)")

    if cls == "fix":
        for req_id, impact in diff.items():
            if impact != "CLARIFIED":
                under(f"{req_id} is {impact}; a fix may only add clarifying scenarios")
    if cls in ("fix", "minor"):
        if cls == "minor" and len(added_or_modified) > int(cfg.get("minor_max_reqs")):
            under(
                f"{len(added_or_modified)} requirements added or modified (limit {cfg.get('minor_max_reqs')})"
            )
        if len(impacted_areas) > 1:
            under(f"requirements of several areas change ({', '.join(sorted(impacted_areas))})")
        if impacted_areas - base_areas:
            under(f"new area(s) {', '.join(sorted(impacted_areas - base_areas))}")
        if "INVARIANTS.md" in changed:
            under("INVARIANTS.md changes")
        if new_adrs:
            under(f"new ADR(s) {', '.join(new_adrs)}")
        if deps_added:
            under(f"new runtime dependencies {', '.join(sorted(deps_added))}")
        if any(name in ("pyproject.toml", "uv.lock") for name in changed):
            under("pyproject.toml or uv.lock changes")
    if deps_added and not change.front.get("adrs"):
        errors.append(
            f"INV-016: new runtime dependencies {', '.join(sorted(deps_added))} need an ADR listed in 'adrs'"
        )
    if cls != "harness":
        script_written = {cfg.lock_rel, common.QUESTIONS, common.APPROVALS}
        touched = [
            n
            for n in changed
            if n not in script_written and any(common.glob_match(n, p) for p in HARNESS_PATHS)
        ]
        if touched:
            errors.append(
                f"harness files changed in a {cls} change: {', '.join(touched)}; use class harness"
            )

    missing_areas = impacted_areas - set(common.front_list(change.front, "areas"))
    if missing_areas:
        errors.append(f"front matter 'areas' must list {', '.join(sorted(missing_areas))}")

    markers = common.scan_markers(root)
    marked = {req for test in markers for req in test.reqs}
    for req_id, impact in diff.items():
        if impact != "REMOVED" and req_id not in marked:
            errors.append(
                f"{req_id} ({impact}) has no acceptance test with @pytest.mark.req({req_id!r})"
            )
    for test in markers:
        for req_id in test.reqs:
            if req_id not in new_index.requirements:
                errors.append(f"{test.node_id} references unknown requirement {req_id}")

    document = common.load_features(root)
    errors.extend(common.validate_features(root, document))
    features = [f for f in document["features"] if f["change"] == change.id]
    for feature in features:
        if feature["status"] == "idea":
            errors.append(f"{feature['id']} belongs to {change.id} but is still an idea")
        for req_id in feature["reqs"]:
            if req_id not in new_index.requirements:
                errors.append(f"{feature['id']} references unknown requirement {req_id}")
        for node in feature["acceptance_tests"]:
            if not (root / node.split("::")[0]).exists():
                errors.append(f"{feature['id']} lists missing acceptance test file {node}")
    by_id = common.features_by_id(document)
    for idea in common.front_list(change.front, "ideas"):
        if str(idea) not in by_id:
            errors.append(f"front matter 'ideas' lists unknown feature {idea}")
    planned = ORDER[change.status] >= ORDER["ready-for-gate-2"]
    if (
        planned
        and change.status not in ("rejected", "withdrawn")
        and not features
        and cls != "harness"
    ):
        errors.append(f"{change.id} has no features yet")
    errors.extend(architecture_errors(root, cfg, features, result.warnings, cls))
    return result


def architecture_errors(
    root: Path,
    cfg: common.Config,
    features: list[dict[str, Any]],
    warnings: list[str],
    cls: str,
) -> list[str]:
    """INV-007: the change keeps config/architecture.toml valid and declares every package it
    adds; eval scenarios need declared LLM use."""
    try:
        decl = architecture.load(root)
    except architecture.DeclarationError as exc:
        return [f"{architecture.PATH}: {problem}" for problem in exc.problems]
    errors = architecture.undeclared(root, str(cfg.get("src_dir")), decl)
    if not decl.llm:
        for feature in features:
            if feature["evals"]:
                errors.append(
                    f"{feature['id']} lists eval scenarios, but {architecture.PATH} declares "
                    "no LLM use ([llm] enabled = true)"
                )
    if decl.empty and features and cls != "harness":
        warnings.append(
            f"{architecture.PATH} declares no layers yet: the first product change declares the "
            "architecture (an ADR and the file) before a feature adds a package to "
            f"{cfg.get('src_dir')}/"
        )
    return errors


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def next_number(root: Path) -> int:
    numbers = [int(c.number) for c in common.list_changes(root)]
    for line in common.git(
        root, "branch", "--list", "change/*", "--format=%(refname:short)"
    ).splitlines():
        match = re.match(r"change/(\d{4})-", line.strip())
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def read_brief(root: Path, brief: str) -> str:
    """The brief: the content of an existing file (absolute or from the root), else the text."""
    candidate = Path(brief).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    if len(brief) < 1024 and candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    return brief


def cmd_new(
    root: Path,
    cfg: common.Config,
    slug: str,
    cls: str,
    ideas: Sequence[str],
    brief: str | None = None,
    no_start: bool = False,
) -> int:
    common.require_owner("change.py new")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise common.UsageError("slug must be lowercase words separated by hyphens")
    if not common.is_clean(root):
        raise common.UsageError("the working tree is not clean; commit or stash first")
    by_id = common.features_by_id(common.load_features(root))
    for idea in ideas:
        if by_id.get(idea, {}).get("status") != "idea":
            raise common.UsageError(f"{idea} is not an idea in feature_list.json")
    change_id = f"{next_number(root):04d}-{slug}"
    templates = root / "changes/_templates"
    target = root / "changes" / change_id
    common.git(root, "switch", "-q", "-c", f"{cfg.branch_prefix}{change_id}")
    target.mkdir(parents=True)
    proposal = (templates / "proposal.md").read_text(encoding="utf-8")
    front, body = common.parse_front_matter(proposal)
    front.update(
        {
            "id": change_id,
            "title": slug.replace("-", " "),
            "class": cls,
            "status": "draft",
            "created": common.today(),
            "ideas": list(ideas),
        }
    )
    body = body.replace("NNNN. Title", f"{change_id[:4]}. {slug.replace('-', ' ')}")
    (target / "proposal.md").write_text(common.render_front_matter(front, body), encoding="utf-8")
    names = ["review.md"] + (["design.md"] if cls in ("major", "harness") else [])
    for name in names:
        text = (templates / name).read_text(encoding="utf-8")
        (target / name).write_text(
            text.replace("NNNN. Title", f"{change_id[:4]}. {slug.replace('-', ' ')}"),
            encoding="utf-8",
        )
    if brief is not None and brief.strip():
        text = read_brief(root, brief).strip()
        (target / "brief.md").write_text(
            f"# Brief for {change_id}\n\nThe owner's request, as given to `change.py new`.\n\n"
            f"{text}\n",
            encoding="utf-8",
        )
    common.save_approval(root, change_id, opened=common.now_utc())
    relock_and_commit(root, cfg, f"{change_id[:4]}: open change {slug} ({cls})")
    print(f"created changes/{change_id} on branch {cfg.branch_prefix}{change_id}")
    if brief is None or not brief.strip():
        print("Next: write proposal.md (planner draft mode or interactively).")
        return common.EXIT_OK
    launch_next(root, cfg, change_id, "plan", no_start)
    return common.EXIT_OK


def launch_next(root: Path, cfg: common.Config, change_id: str, step: str, no_start: bool) -> None:
    """Start the step that follows an owner decision; the decision is already committed."""
    launch = common.load_harness_module("launch")
    change = common.find_change(root, change_id)
    try:
        launch.start(root, cfg, step, change=change, no_start=no_start)
    except (common.UsageError, common.HarnessError) as exc:
        print(f"Not started: {exc}")


def print_validation(result: Validation, as_json: bool) -> None:
    if as_json:
        common.emit_json(
            {
                "change": result.change,
                "ok": result.ok,
                "errors": result.errors,
                "warnings": result.warnings,
                "spec_diff": result.diff,
            }
        )
        return
    print(f"validate {result.change}: {'ok' if result.ok else 'FAILED'}")
    for error in result.errors:
        print(f"  error: {error}")
    for warning in result.warnings:
        print(f"  warning: {warning}")


def resolve(root: Path, cfg: common.Config, ref: str | None) -> common.Change:
    if ref:
        return common.find_change(root, ref)
    change = common.change_for_branch(root, common.current_branch(root), cfg.branch_prefix)
    if change is None:
        raise common.UsageError("not on a change branch; give the change number")
    return change


def require_branch(root: Path, cfg: common.Config, change: common.Change) -> None:
    branch = common.current_branch(root)
    if branch != f"{cfg.branch_prefix}{change.id}":
        raise common.UsageError(
            f"switch to {cfg.branch_prefix}{change.id} first (current: {branch})"
        )


def commit(root: Path, message: str, *trailers: str) -> None:
    common.git(root, "add", "-A", "changes", common.FEATURE_LIST)
    if (root / common.APPROVALS).exists():
        common.git(root, "add", common.APPROVALS)
    cfg = common.load_config(root)
    if cfg.lock_path.exists():
        common.git(root, "add", cfg.lock_rel)
    args = ["commit", "-q", "-m", message]
    if trailers:
        args += ["-m", "\n".join(trailers)]
    common.git(root, *args)


def cmd_ready(root: Path, cfg: common.Config, change: common.Change) -> int:
    require_branch(root, cfg, change)
    record = common.approval(root, change.id)
    if record["gate2"] or record["final"]:
        raise common.UsageError(f"{change.id} already passed gate 2 or is final")
    if change.cls in ("major", "harness") and not record["gate1"]:
        raise common.UsageError(f"{change.id} is {change.cls}; gate 1 must be approved first")
    allowed = "proposal-approved" if change.cls in ("major", "harness") else "draft"
    if change.status != allowed:
        raise common.UsageError(f"{change.id} is {change.status}; ready needs status {allowed}")
    change.front["status"] = "ready-for-gate-2"
    result = validate(root, cfg, change)
    print_validation(result, False)
    if not result.ok:
        return common.EXIT_FAILED
    common.update_front_matter(change.dir / "proposal.md", status="ready-for-gate-2")
    print(
        f"{change.id} is ready for gate 2; the owner approves with change.py approve {change.number} --gate 2"
    )
    return common.EXIT_OK


def refuse_unreviewed_differences(
    root: Path, cfg: common.Config, change: common.Change, gate: int
) -> None:
    """A re-lock signs the tree, so it must contain nothing the gate did not review.

    Blocking differences (paths the planner may not write) are never signed. At gate 1 only the
    change folder and new ADRs may differ from the lock (draft mode writes nothing else).
    """
    integrity = common.load_harness_module("integrity")
    life = integrity.classify(root, cfg)
    if life.blocking:
        raise common.UsageError(
            "protected files differ from the lock outside the planner's paths; review them and run "
            "integrity.py lock first:\n  " + "\n  ".join(life.blocking)
        )
    if gate == 1:
        early = [
            line
            for line in life.pending_gate2
            if not line.split()[1].startswith((f"changes/{change.id}/", "docs/adr/"))
        ]
        if early:
            raise common.UsageError(
                "gate 1 reviews only the proposal, design and proposed ADRs, but these also changed:\n  "
                + "\n  ".join(early)
            )


def relock_and_commit(root: Path, cfg: common.Config, message: str) -> None:
    integrity = common.load_harness_module("integrity")
    integrity.lock(root, cfg)
    commit(root, message, "Harness-Lock: owner")


def cmd_approve(
    root: Path, cfg: common.Config, change: common.Change, gate: int, no_start: bool = False
) -> int:
    common.require_owner("change.py approve")
    if not common.is_clean(root):
        raise common.UsageError("the working tree is not clean; commit first")
    require_branch(root, cfg, change)
    record = common.approval(root, change.id)
    if record["final"] or record["retroactive"]:
        raise common.UsageError(f"{change.id} is final ({record['final'] or 'retroactive'})")
    refuse_unreviewed_differences(root, cfg, change, gate)
    now = common.now_utc()
    if gate == 1:
        if change.cls not in ("major", "harness"):
            raise common.UsageError(
                f"gate 1 applies only to major and harness changes, not {change.cls}"
            )
        if record["gate1"]:
            raise common.UsageError(f"{change.id}: gate 1 is already approved ({record['gate1']})")
        if change.status != "draft":
            raise common.UsageError(f"{change.id} is {change.status}; gate 1 needs draft")
        common.save_approval(root, change.id, gate1=now)
        common.update_front_matter(
            change.dir / "proposal.md", status="proposal-approved", gate1_approved_at=now
        )
        relock_and_commit(root, cfg, f"{change.number}: gate 1 approved")
        print(f"{change.id}: gate 1 approved and recorded in {common.APPROVALS}")
        launch_next(root, cfg, change.id, "plan", no_start)
        return common.EXIT_OK
    if record["gate2"]:
        raise common.UsageError(f"{change.id}: gate 2 is already approved ({record['gate2']})")
    if change.cls in ("major", "harness") and not record["gate1"]:
        raise common.UsageError(f"{change.id} is {change.cls}; approve gate 1 first")
    if change.status != "ready-for-gate-2":
        raise common.UsageError(f"{change.id} is {change.status}; gate 2 needs ready-for-gate-2")
    result = validate(root, cfg, change)
    if not result.ok:
        print_validation(result, False)
        raise common.UsageError("validate fails; gate 2 refused")
    common.save_approval(root, change.id, gate2=now)
    common.update_front_matter(change.dir / "proposal.md", status="approved", gate2_approved_at=now)
    relock_and_commit(root, cfg, f"{change.number}: gate 2 approved")
    print(
        f"{change.id}: gate 2 approved and recorded in {common.APPROVALS}; protected files re-locked"
    )
    launch_next(root, cfg, change.id, "build", no_start)
    return common.EXIT_OK


def session_stats(root: Path, change_id: str) -> str | None:
    records = [
        r
        for r in common.read_jsonl(root / "harness/logs/sessions.jsonl")
        if r.get("change") == change_id
    ]
    if not records:
        return None
    turns = sum(int(r.get("turns") or 0) for r in records)
    cost = sum(float(r.get("cost_usd") or 0) for r in records)
    roles = ", ".join(
        f"{role} {count}"
        for role, count in sorted(Counter(str(r.get("role")) for r in records).items())
    )
    return f"{len(records)} agent session(s) ({roles}), {turns} turns, indicative cost ${cost:.2f}"


def pr_description(
    root: Path,
    change: common.Change,
    features: list[dict[str, Any]],
    removed_ideas: list[dict[str, Any]] | None = None,
) -> str:
    sections = common.level2_sections(change.body)
    table, _ = impact_table(change)
    done = [f for f in features if f["status"] == "done"]
    lines = [
        f"# {change.id}: {change.front.get('title')}",
        "",
        "## Summary",
        sections.get("Outcome", "").strip(),
        "",
    ]
    lines += (
        ["## Requirements", *(f"- {r}: {i}" for r, i in table.items())]
        if table
        else ["## Requirements", "- none"]
    )
    lines += ["", "## Features"]
    if done:
        lines += [f"- {f['id']} {f['title']} (verified {f['verified_commit'][:10]})" for f in done]
    else:
        lines.append(f"- none ({change.cls} change)" if change.cls == "harness" else "- none")
    if removed_ideas:
        lines += [
            "",
            "## Backlog ideas implemented",
            *(f"- {i['id']} {i['title']}" for i in removed_ideas),
        ]
    stats = session_stats(root, change.id)
    lines += ["", "## Test evidence"]
    if done:
        lines.append(f"- `verify_feature.py` passed for {', '.join(f['id'] for f in done)}.")
    lines.append("- `trace.py --strict` and `check_all.py` passed at close.")
    if stats:
        lines.append(f"- {stats}.")
    if any(f["evals"] for f in features):
        lines += [
            "",
            "## Eval deltas",
            "- See the latest file in evals/results/ against evals/baseline.json.",
        ]
    return "\n".join(lines)


def retire_implemented_ideas(root: Path, change: common.Change) -> list[dict[str, Any]]:
    """Ideas listed in the change that are still ideas are retired at close (change 0004).

    They keep their entry and ID (IDs are never reused), get status `retired` and the
    implementing change, and no longer appear in the backlog.
    """
    wanted = set(common.front_list(change.front, "ideas"))
    document = common.load_features(root)
    retired = [f for f in document["features"] if f["id"] in wanted and f["status"] == "idea"]
    for feature in retired:
        feature["status"] = "retired"
        feature["change"] = change.id
    if retired:
        errors = common.validate_features(root, document)
        if errors:
            raise common.HarnessError(
                "retiring ideas would make feature_list.json invalid:\n  " + "\n  ".join(errors)
            )
        common.save_features(root, document)
    return retired


def cmd_close(root: Path, cfg: common.Config, change: common.Change) -> int:
    common.require_owner("change.py close")
    require_branch(root, cfg, change)
    if not common.is_clean(root):
        raise common.UsageError("the working tree is not clean; commit first")
    if not common.approval(root, change.id)["gate2"]:
        raise common.UsageError(
            f"{change.id} has no gate 2 in {common.APPROVALS}; close needs gate 2"
        )
    if change.status != "approved":
        raise common.UsageError(f"{change.id} is {change.status}; close needs approved")
    document = common.load_features(root)
    features = [
        f for f in document["features"] if f["change"] == change.id and f["status"] != "dropped"
    ]
    open_features = [f["id"] for f in features if f["status"] != "done"]
    if open_features:
        raise common.HarnessError(f"features not done: {', '.join(open_features)}")
    harness_trace = common.load_harness_module("trace")
    report = harness_trace.build_report(root, areas=common.front_list(change.front, "areas"))
    if report.gaps:
        raise common.HarnessError("trace --strict fails:\n  " + "\n  ".join(report.gaps))
    cmd = [str(part) for part in cfg.get("check_all_cmd")]
    check = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
    if check.returncode != 0:
        tail = "\n".join((check.stdout + check.stderr).splitlines()[-30:])
        raise common.HarnessError(f"check_all failed:\n{tail}")
    removed_ideas = retire_implemented_ideas(root, change)
    now = common.now_utc()
    common.save_approval(root, change.id, implemented=now)
    common.update_front_matter(change.dir / "proposal.md", status="implemented", implemented_at=now)
    relock_and_commit(root, cfg, f"{change.number}: implemented")
    print(f"{change.id} is implemented. PR description:\n")
    print(pr_description(root, common.find_change(root, change.id), features, removed_ideas))
    return common.EXIT_OK


def cmd_final(
    root: Path, cfg: common.Config, change: common.Change, status: str, reason: str | None
) -> int:
    common.require_owner(f"change.py {status}")
    record = common.approval(root, change.id)
    if record["final"] or change.status in ("merged", "rejected", "withdrawn"):
        raise common.UsageError(f"{change.id} is already {record['final'] or change.status}")
    if status == "merged" and not (record["gate2"] and record["implemented"]):
        raise common.UsageError(
            f"{change.id} has no gate 2 and implemented in {common.APPROVALS}; mark-merged needs both"
        )
    if not common.is_clean(root):
        raise common.UsageError("the working tree is not clean; commit first")
    common.save_approval(root, change.id, final=status)
    common.update_front_matter(change.dir / "proposal.md", status=status)
    if reason:
        review = change.dir / "review.md"
        with review.open("a", encoding="utf-8") as handle:
            handle.write(f"\n## {status.capitalize()} ({common.today()})\n\n- Reason: {reason}\n")
    relock_and_commit(root, cfg, f"{change.number}: {status}")
    print(f"{change.id}: {status} (recorded in {common.APPROVALS})")
    return common.EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="change.py", description="Change lifecycle (changes/README.md)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_new = sub.add_parser("new", help="start a change: folder, templates, branch")
    p_new.add_argument("slug")
    p_new.add_argument("--class", dest="cls", required=True, choices=common.CHANGE_CLASSES)
    p_new.add_argument("--from-idea", dest="ideas", action="append", default=[])
    p_new.add_argument("--brief", help="the request in plain words, or a path to a brief file")
    p_new.add_argument("--no-start", action="store_true", help="do not start the planner")
    p_list = sub.add_parser("list", help="list changes")
    p_list.add_argument("--status", choices=common.CHANGE_STATUSES)
    p_list.add_argument("--json", action="store_true")
    p_show = sub.add_parser("show", help="show one change")
    p_show.add_argument("change")
    p_validate = sub.add_parser("validate", help="validate a change against its diff")
    p_validate.add_argument("change", nargs="?")
    p_validate.add_argument("--json", action="store_true")
    p_ready = sub.add_parser("ready", help="validate and mark ready for gate 2")
    p_ready.add_argument("change")
    p_approve = sub.add_parser("approve", help="owner only: approve a gate")
    p_approve.add_argument("change")
    p_approve.add_argument("--gate", type=int, required=True, choices=[1, 2])
    p_approve.add_argument("--no-start", action="store_true", help="do not start the next step")
    p_close = sub.add_parser("close", help="mark implemented and print the PR description")
    p_close.add_argument("change")
    p_merged = sub.add_parser("mark-merged", help="owner only: final status merged")
    p_merged.add_argument("change")
    for name in ("reject", "withdraw"):
        p_final = sub.add_parser(name, help=f"owner only: {name} a change")
        p_final.add_argument("change")
        p_final.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    root = common.find_root()
    cfg = common.load_config(root)
    if args.command == "new":
        return cmd_new(root, cfg, args.slug, args.cls, args.ideas, args.brief, args.no_start)
    if args.command == "list":
        changes = [
            c for c in common.list_changes(root) if not args.status or c.status == args.status
        ]
        if args.json:
            common.emit_json([{"id": c.id, **c.front} for c in changes])
        else:
            for c in changes:
                print(f"{c.id:<32} {c.cls:<8} {c.status}")
            if not changes:
                print("no changes")
        return common.EXIT_OK
    if args.command == "show":
        change = common.find_change(root, args.change)
        print((change.dir / "proposal.md").read_text(encoding="utf-8"))
        return common.EXIT_OK
    change = resolve(root, cfg, getattr(args, "change", None))
    if args.command == "validate":
        result = validate(root, cfg, change)
        print_validation(result, args.json)
        return common.EXIT_OK if result.ok else common.EXIT_FAILED
    if args.command == "ready":
        return cmd_ready(root, cfg, change)
    if args.command == "approve":
        return cmd_approve(root, cfg, change, args.gate, args.no_start)
    if args.command == "close":
        return cmd_close(root, cfg, change)
    if args.command == "mark-merged":
        return cmd_final(root, cfg, change, "merged", None)
    if args.command in ("reject", "withdraw"):
        return cmd_final(
            root, cfg, change, "rejected" if args.command == "reject" else "withdrawn", args.reason
        )
    return common.EXIT_USAGE


if __name__ == "__main__":
    sys.exit(common.run_main(main))
