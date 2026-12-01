"""The only way a feature becomes passing (INV-002).

Usage:
  verify_feature.py <ID>                 verify one feature and record the result
  verify_feature.py --regression         run the regression set only
  verify_feature.py --status [--short] [--change NNNN] [--json]
  verify_feature.py --next [--change NNNN] [--json]
  verify_feature.py --remaining [--change NNNN]
  verify_feature.py --passing-count [--change NNNN]

Verifying <ID> requires a clean working tree: commit the implementation first
(`git commit -m "<ID>: <title>"`). Steps, stopping at the first failure:
integrity check, diff size of the feature (its `<ID>:` commits on the change branch, at most
`max_diff_lines`; a larger feature must be split), secret scan, security scan (bandit, blocking
at `security_severity`), static checks from [tool.harness.verify] (ruff, pyright, the layer
contracts from config/architecture.toml), architecture tests, the feature's own tests
(tests/features/test_<ID>_*.py), its acceptance tests, its eval scenarios in offline mode
(only with declared LLM use), and the regression set (tests and acceptance tests of every
other done feature).

On success the script writes `passes`, `status: done`, `verified_at` and `verified_commit`
(the implementation commit), freezes the feature's tests in the integrity lock, and commits
both files as "<ID>: verified". Verifying a feature that is already done re-runs the steps
and changes nothing. On failure nothing changes and the reason is appended to
harness/logs/verify.jsonl.

Exit codes: 0 ok, 1 verification failed or nothing found, 2 usage error or precondition.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import architecture
import common
import integrity

sys.path.insert(0, str(Path(__file__).resolve().parent / "checks"))

import secret_scan
import security_scan

VERIFY_LOG = "harness/logs/verify.jsonl"


@dataclass
class StepResult:
    name: str
    ok: bool
    output: str


def feature_tests(root: Path, feature_id: str) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in (root / "tests/features").glob(f"test_{feature_id}_*.py")
    )


def run_step(root: Path, name: str, cmd: Sequence[str], timeout: int) -> StepResult:
    try:
        result = subprocess.run(
            list(cmd), cwd=root, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return StepResult(name, False, f"timed out after {timeout} s: {' '.join(cmd)}")
    except FileNotFoundError as exc:
        return StepResult(name, False, f"command not found: {exc}")
    output = (result.stdout + result.stderr).strip()
    return StepResult(name, result.returncode == 0, output)


def pytest_cmd(cfg: common.Config, targets: Sequence[str]) -> list[str]:
    return [*cfg.get("pytest_cmd"), "-q", "-p", "no:cacheprovider", *targets]


def regression_targets(root: Path, document: dict[str, Any], exclude: str | None) -> list[str]:
    targets: list[str] = []
    for feature in document["features"]:
        if feature["status"] != "done" or feature["id"] == exclude:
            continue
        targets.extend(feature_tests(root, feature["id"]))
        targets.extend(feature["acceptance_tests"])
    return list(dict.fromkeys(targets))


def run_regression(
    root: Path, cfg: common.Config, document: dict[str, Any], exclude: str | None = None
) -> StepResult:
    targets = regression_targets(root, document, exclude)
    if not targets:
        return StepResult("regression", True, "no passing features yet")
    timeout = int(cfg.verify["step_timeout_s"])
    return run_step(root, "regression", pytest_cmd(cfg, targets), timeout)


def feature_commits(root: Path, cfg: common.Config, feature_id: str) -> list[str]:
    """The feature's own commits on this branch: subject `<ID>: ...`, except the record
    commits the harness makes (`<ID>: verified`, `<ID>: blocked by ...`)."""
    base = common.merge_base(root, cfg.main_branch)
    span = f"{base}..HEAD" if base else "HEAD"
    out = common.git(root, "log", "--format=%H%x00%s", span, check=False)
    commits: list[str] = []
    for line in out.splitlines():
        sha, _, subject = line.partition("\0")
        if not subject.startswith(f"{feature_id}:"):
            continue
        rest = subject[len(feature_id) + 1 :].strip()
        if rest == "verified" or rest.startswith("blocked by "):
            continue
        commits.append(sha)
    return commits


def feature_diff_lines(
    root: Path, cfg: common.Config, feature_id: str
) -> tuple[int, dict[str, int]]:
    """Added plus deleted lines of the feature's commits per file, without excluded paths."""
    exclude = [str(p) for p in cfg.verify.get("diff_exclude", [])]
    per_file: dict[str, int] = {}
    for sha in feature_commits(root, cfg, feature_id):
        out = common.git(root, "show", "--numstat", "--format=", sha, check=False)
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
                continue  # binary files count as zero lines
            path = parts[2]
            if any(common.glob_match(path, pattern) for pattern in exclude):
                continue
            per_file[path] = per_file.get(path, 0) + int(parts[0]) + int(parts[1])
    return sum(per_file.values()), per_file


def diff_size_step(root: Path, cfg: common.Config, feature_id: str) -> StepResult:
    cap = int(cfg.verify.get("max_diff_lines", 0) or 0)
    total, per_file = feature_diff_lines(root, cfg, feature_id)
    if cap <= 0:
        return StepResult("diff size", True, f"{total} lines changed (no cap)")
    if total <= cap:
        return StepResult("diff size", True, f"{total} of at most {cap} lines changed")
    largest = sorted(per_file.items(), key=lambda item: -item[1])[:8]
    detail = "\n".join(f"  {lines:>6}  {path}" for path, lines in largest)
    return StepResult(
        "diff size",
        False,
        f"{feature_id} changes {total} lines, more than the cap of {cap} "
        "([tool.harness.verify] max_diff_lines). The feature is too large for one reviewable "
        "step: split it. Write a question in harness/questions.md that proposes smaller "
        "features; the planner splits it through the change.\nLargest files:\n" + detail,
    )


def secrets_step(root: Path) -> StepResult:
    findings = secret_scan.scan(root, False)
    lines = [f"finding: {f}" for f in findings]
    return StepResult("secret scan", not findings, "\n".join(lines) or "clean")


def security_step(root: Path, cfg: common.Config) -> StepResult:
    try:
        blocking, info = security_scan.scan(root, cfg)
    except common.HarnessError as exc:
        return StepResult("security scan", False, str(exc))
    lines = [f"blocking: {f}" for f in blocking] + [f"info: {f}" for f in info]
    if blocking:
        lines.append("Fix the code. A justified exception gets `# nosec <test id>` with a reason.")
    return StepResult("security scan", not blocking, "\n".join(lines) or "clean")


def blocking_questions(root: Path, feature_id: str) -> list[str]:
    return [q.id for q in common.open_questions(root) if feature_id in q.features]


def eligible(root: Path, document: dict[str, Any], feature: dict[str, Any]) -> bool:
    by_id = common.features_by_id(document)
    if feature["status"] != "todo":
        return False
    if any(by_id.get(dep, {}).get("status") != "done" for dep in feature["depends_on"]):
        return False
    return not blocking_questions(root, feature["id"])


def change_filter(root: Path, cfg: common.Config, explicit: str | None) -> str | None:
    if explicit:
        return common.find_change(root, explicit).id
    change = common.change_for_branch(root, common.current_branch(root), cfg.branch_prefix)
    return change.id if change else None


def scoped(document: dict[str, Any], change_id: str | None) -> list[dict[str, Any]]:
    return [
        f
        for f in document["features"]
        if f["status"] not in ("idea", "retired")
        and (change_id is None or f["change"] == change_id)
    ]


def next_feature(
    root: Path, document: dict[str, Any], change_id: str | None
) -> dict[str, Any] | None:
    candidates = [f for f in scoped(document, change_id) if eligible(root, document, f)]
    candidates.sort(key=lambda f: (f["priority"], f["id"]))
    return candidates[0] if candidates else None


def check_preconditions(
    root: Path, cfg: common.Config, document: dict[str, Any], feature_id: str
) -> dict[str, Any]:
    by_id = common.features_by_id(document)
    feature = by_id.get(feature_id)
    if feature is None:
        raise common.UsageError(f"unknown feature {feature_id}")
    if feature["status"] not in ("todo", "done"):
        raise common.UsageError(f"{feature_id} has status {feature['status']}; only todo or done")
    unmet = [dep for dep in feature["depends_on"] if by_id.get(dep, {}).get("status") != "done"]
    if unmet:
        raise common.UsageError(
            f"{feature_id} depends on features that do not pass: {', '.join(unmet)}"
        )
    questions = blocking_questions(root, feature_id)
    if questions:
        raise common.UsageError(
            f"{feature_id} is blocked by open question(s) {', '.join(questions)}"
        )
    branch = common.current_branch(root)
    expected = f"{cfg.branch_prefix}{feature['change']}"
    if branch != expected:
        raise common.UsageError(
            f"{feature_id} belongs to {expected}, but the current branch is {branch}"
        )
    if not feature_tests(root, feature_id):
        raise common.UsageError(
            f"{feature_id} has no own tests: create tests/features/test_{feature_id}_<topic>.py"
        )
    if not common.is_clean(root):
        dirty = ", ".join(common.dirty_files(root)[:10])
        raise common.UsageError(
            f"the working tree is not clean ({dirty}); commit the implementation first "
            f'with git commit -m "{feature_id}: {feature["title"]}"'
        )
    return feature


def verification_steps(
    root: Path, cfg: common.Config, document: dict[str, Any], feature: dict[str, Any]
) -> list[tuple[str, Any]]:
    timeout = int(cfg.verify["step_timeout_s"])
    steps: list[tuple[str, Any]] = []

    def integrity_step() -> StepResult:
        result = integrity.check(root, cfg)
        return StepResult("integrity", result.ok, "\n".join(result.lines()) or "ok")

    steps.append(("integrity", integrity_step))
    steps.append(("diff size", lambda: diff_size_step(root, cfg, feature["id"])))
    steps.append(("secret scan", lambda: secrets_step(root)))
    steps.append(("security scan", lambda: security_step(root, cfg)))
    for static in cfg.verify["static"]:
        steps.append(
            (static["name"], lambda s=static: run_step(root, s["name"], s["cmd"], timeout))
        )
    arch = str(cfg.verify["architecture_tests"])
    if any((root / arch).glob("test_*.py")):
        steps.append(
            (
                "architecture tests",
                lambda: run_step(root, "architecture tests", pytest_cmd(cfg, [arch]), timeout),
            )
        )
    own = feature_tests(root, feature["id"])
    steps.append(
        ("feature tests", lambda: run_step(root, "feature tests", pytest_cmd(cfg, own), timeout))
    )
    if feature["acceptance_tests"]:
        steps.append(
            (
                "acceptance tests",
                lambda: run_step(
                    root, "acceptance tests", pytest_cmd(cfg, feature["acceptance_tests"]), timeout
                ),
            )
        )
    if feature["evals"]:
        runner = root / "evals/run_evals.py"
        python = str(cfg.get("python"))
        llm = architecture.load_or_empty(root)[0].llm

        def evals_step() -> StepResult:
            if not llm:
                return StepResult(
                    "evals (offline)",
                    False,
                    f"the feature lists evals, but {architecture.PATH} declares no LLM use",
                )
            if not runner.exists():
                return StepResult("evals (offline)", False, "evals/run_evals.py does not exist")
            cmd = [
                python,
                str(runner),
                "--offline",
                *[a for s in feature["evals"] for a in ("--scenario", s)],
            ]
            return run_step(root, "evals (offline)", cmd, timeout)

        steps.append(("evals (offline)", evals_step))
    steps.append(("regression", lambda: run_regression(root, cfg, document, exclude=feature["id"])))
    return steps


def log_result(root: Path, record: dict[str, Any]) -> None:
    common.append_jsonl(root / VERIFY_LOG, {"time": common.now_utc(), **record})


def verify(root: Path, cfg: common.Config, feature_id: str) -> int:
    document = common.load_features(root)
    errors = common.validate_features(root, document)
    if errors:
        raise common.UsageError("feature_list.json is invalid:\n  " + "\n  ".join(errors))
    feature = check_preconditions(root, cfg, document, feature_id)
    head = common.head_commit(root)
    for name, step in verification_steps(root, cfg, document, feature):
        print(f"--> {name}", flush=True)
        result: StepResult = step()
        if not result.ok:
            tail = "\n".join(result.output.splitlines()[-40:])
            print(f"FAILED at step '{name}':\n{tail}")
            log_result(
                root,
                {
                    "feature": feature_id,
                    "ok": False,
                    "step": name,
                    "commit": head,
                    "output": tail[-4000:],
                },
            )
            return common.EXIT_FAILED
    if feature["status"] == "done":
        print(
            f"{feature_id} passes; it was already verified at {feature['verified_at']} (no changes)"
        )
        log_result(
            root,
            {"feature": feature_id, "ok": True, "step": None, "commit": head, "reverified": True},
        )
        return common.EXIT_OK
    feature.update(
        {"passes": True, "status": "done", "verified_at": common.now_utc(), "verified_commit": head}
    )
    common.save_features(root, document)
    integrity.freeze(root, cfg, feature_id, feature_tests(root, feature_id))
    role = common.current_role() or "undeclared"
    common.git(root, "add", common.FEATURE_LIST, cfg.lock_rel)
    common.git(
        root,
        "commit",
        "-q",
        "-m",
        f"{feature_id}: verified",
        "-m",
        f"Harness-Role: {role}\nHarness-Feature: {feature_id}",
    )
    log_result(root, {"feature": feature_id, "ok": True, "step": None, "commit": head})
    print(f"{feature_id} passes: recorded as done at {head} and committed '{feature_id}: verified'")
    return common.EXIT_OK


def status_rows(document: dict[str, Any], change_id: str | None) -> list[dict[str, Any]]:
    return [
        {k: f[k] for k in ("id", "title", "change", "status", "priority", "passes", "blocked_by")}
        for f in scoped(document, change_id)
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_feature.py",
        description="Verify a feature (the only path to passing), or report feature status.",
    )
    parser.add_argument("feature", nargs="?", help="feature ID to verify, for example F001")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--regression", action="store_true", help="run the regression set only")
    mode.add_argument("--status", action="store_true", help="feature status table")
    mode.add_argument("--next", action="store_true", help="highest-priority buildable feature")
    mode.add_argument("--remaining", action="store_true", help="number of features not done")
    mode.add_argument("--passing-count", action="store_true", help="number of done features")
    parser.add_argument("--short", action="store_true", help="with --status: one line")
    parser.add_argument("--change", help="limit to one change (NNNN or NNNN-slug)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = common.find_root()
    cfg = common.load_config(root)
    reporting = args.status or args.next or args.remaining or args.passing_count
    if args.feature and (reporting or args.regression):
        raise common.UsageError("give either a feature ID or one mode flag")
    if args.feature:
        return verify(root, cfg, args.feature)
    document = common.load_features(root)
    if args.regression:
        result = run_regression(root, cfg, document)
        print(f"regression: {'ok' if result.ok else 'FAILED'}")
        if not result.ok:
            print("\n".join(result.output.splitlines()[-40:]))
        return common.EXIT_OK if result.ok else common.EXIT_FAILED
    change_id = change_filter(root, cfg, args.change)
    features = scoped(document, change_id)
    if args.next:
        feature = next_feature(root, document, change_id)
        if args.json:
            common.emit_json(feature)
        elif feature:
            print(f"{feature['id']}: {feature['title']}")
        else:
            print("no buildable feature (all done, blocked or waiting on dependencies)")
        return common.EXIT_OK if feature else common.EXIT_FAILED
    if args.remaining:
        print(sum(1 for f in features if f["status"] in ("todo", "blocked")))
        return common.EXIT_OK
    if args.passing_count:
        print(sum(1 for f in features if f["status"] == "done"))
        return common.EXIT_OK
    if args.status:
        rows = status_rows(document, change_id)
        counts = {
            s: sum(1 for r in rows if r["status"] == s)
            for s in ("done", "todo", "blocked", "dropped")
        }
        if args.json:
            common.emit_json({"change": change_id, "counts": counts, "features": rows})
        elif args.short:
            print(
                f"features{' in ' + change_id if change_id else ''}: done {counts['done']}/{len(rows)}, "
                f"todo {counts['todo']}, blocked {counts['blocked']}"
            )
        else:
            for row in rows:
                flag = "PASS" if row["passes"] else "    "
                extra = f" (blocked by {row['blocked_by']})" if row["blocked_by"] else ""
                print(f"{flag} {row['id']} {row['status']:<8} {row['title']}{extra}")
            if not rows:
                print("no features")
        return common.EXIT_OK
    parser.print_help()
    return common.EXIT_USAGE


if __name__ == "__main__":
    sys.exit(common.run_main(main))
