"""Integrity lock for protected files (ADR 0006, INV-001, INV-002).

Usage:
  integrity.py check [--json]        exit 1 if a protected file was added, removed or modified
  integrity.py status [--json]       human summary
  integrity.py lock                  owner only: record hashes of all protected files
  integrity.py freeze --feature ID PATH...
                                     add frozen hashes for a verified feature's own tests

The protected set is every file a coding agent may not write directly (see the permission
matrix in harness/common.py), excluding the lock itself and gitignored files.
`feature_list.json` is hashed in canonical form without volatile fields and idea entries.

Why `freeze` needs no owner role: it only adds entries, only for
`tests/features/test_<ID>_*.py` of a feature that is `done` with a `verified_commit`,
and never overwrites an existing entry. Calling it directly can only make an agent's own
tests harder to change. Removing or rewriting entries happens only through `lock` (owner).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common

LOCK_VERSION = 1


def file_hash(root: Path, rel: str) -> str:
    path = root / rel
    if rel == common.FEATURE_LIST:
        data = common.canonical_feature_list(common.read_json(path)).encode("utf-8")
    else:
        data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def protected_files(root: Path, cfg: common.Config) -> list[str]:
    return [
        rel for rel in common.repo_files(root) if rel != cfg.lock_rel and common.is_protected(rel)
    ]


def read_lock(cfg: common.Config) -> dict[str, Any]:
    if not cfg.lock_path.exists():
        return {"version": LOCK_VERSION, "files": {}, "frozen": {}}
    data = common.read_json(cfg.lock_path)
    data.setdefault("files", {})
    data.setdefault("frozen", {})
    return data


def write_lock(cfg: common.Config, data: dict[str, Any]) -> None:
    data["version"] = LOCK_VERSION
    data["files"] = dict(sorted(data["files"].items()))
    data["frozen"] = dict(sorted(data["frozen"].items()))
    cfg.lock_path.parent.mkdir(parents=True, exist_ok=True)
    common.write_json(cfg.lock_path, data)


def frozen_paths(cfg: common.Config) -> set[str]:
    return set(read_lock(cfg)["frozen"])


@dataclass
class CheckResult:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    lock_missing: bool = False

    @property
    def ok(self) -> bool:
        return not (self.added or self.removed or self.modified or self.lock_missing)

    def to_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "added": self.added,
            "removed": self.removed,
            "modified": self.modified,
            "lock_missing": self.lock_missing,
        }

    def lines(self) -> list[str]:
        out: list[str] = []
        if self.lock_missing:
            out.append("! harness/protected.lock does not exist (owner: run integrity.py lock)")
        out += [f"+ {p}  (added, not in lock)" for p in self.added]
        out += [f"- {p}  (removed)" for p in self.removed]
        out += [f"M {p}  (modified)" for p in self.modified]
        return out


def check(root: Path, cfg: common.Config) -> CheckResult:
    result = CheckResult()
    if not cfg.lock_path.exists():
        result.lock_missing = True
        return result
    lock = read_lock(cfg)
    locked: dict[str, str] = lock["files"]
    current = set(protected_files(root, cfg))
    for rel in sorted(current - set(locked)):
        result.added.append(rel)
    for rel, digest in sorted(locked.items()):
        if not (root / rel).is_file():
            result.removed.append(rel)
        elif file_hash(root, rel) != digest:
            result.modified.append(rel)
    for rel, entry in sorted(lock["frozen"].items()):
        if not (root / rel).is_file():
            result.removed.append(rel)
        elif file_hash(root, rel) != entry["sha256"]:
            result.modified.append(rel)
    return result


@dataclass
class Lifecycle:
    """Integrity differences split by the change lifecycle (change 0001)."""

    branch: str | None
    change: str | None
    lenient: bool
    blocking: list[str] = field(default_factory=list)
    pending_gate2: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocking

    def to_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "branch": self.branch,
            "change": self.change,
            "lenient": self.lenient,
            "blocking": self.blocking,
            "pending_gate2": self.pending_gate2,
        }


def lenient_change(root: Path, cfg: common.Config, branch: str | None) -> str | None:
    """The change whose planner edits may differ from the lock, or None (strict).

    Lenient only on a change/* branch that is not main, whose changes/<id>/ folder exists, and
    whose record in harness/approvals.json shows it opened by the owner, without gate 2, without
    implemented and without a final state. A missing record file is strict. proposal.md is
    never consulted: the planner may write it.
    """
    if not branch or branch == cfg.main_branch or not branch.startswith(cfg.branch_prefix):
        return None
    change_id = branch[len(cfg.branch_prefix) :]
    if not common.CHANGE_ID_RE.match(change_id) or not (root / "changes" / change_id).is_dir():
        return None
    if not (root / common.APPROVALS).exists():
        return None  # no record at all: strict
    record = common.approval(root, change_id)
    if not record["exists"] or not record["opened"]:
        return None  # only changes the owner opened (change.py new) can be lenient
    if record["gate2"] or record["implemented"] or record["final"] or record["retroactive"]:
        return None
    return change_id


def classify(root: Path, cfg: common.Config, env: dict[str, str] | None = None) -> Lifecycle:
    result = check(root, cfg)
    branch = common.resolve_branch(root, env)
    change_id = lenient_change(root, cfg, branch)
    life = Lifecycle(branch, change_id, change_id is not None)
    if result.lock_missing:
        life.blocking.append("! harness/protected.lock does not exist")
        return life
    frozen = frozen_paths(cfg)
    for kind, mark, paths in (
        ("added", "+", result.added),
        ("modified", "M", result.modified),
        ("removed", "-", result.removed),
    ):
        for rel in paths:
            line = f"{mark} {rel}  ({kind})"
            if change_id is not None and branch is not None:
                decision = common.decide(
                    "planner",
                    rel,
                    branch=branch,
                    frozen=rel in frozen,
                    exists=kind != "added",
                    branch_prefix=cfg.branch_prefix,
                )
                if decision.allowed:
                    life.pending_gate2.append(line)
                    continue
            life.blocking.append(line)
    return life


def lock(root: Path, cfg: common.Config) -> dict[str, Any]:
    common.require_owner("integrity.py lock")
    data = read_lock(cfg)
    data["files"] = {rel: file_hash(root, rel) for rel in protected_files(root, cfg)}
    frozen: dict[str, Any] = {}
    for rel, entry in data["frozen"].items():
        if (root / rel).is_file():
            frozen[rel] = {**entry, "sha256": file_hash(root, rel)}
    data["frozen"] = frozen
    write_lock(cfg, data)
    return data


def freeze(root: Path, cfg: common.Config, feature_id: str, paths: Sequence[str]) -> list[str]:
    """Add frozen hashes for a verified feature's tests. Returns the newly frozen paths."""
    features = common.features_by_id(common.load_features(root))
    feature = features.get(feature_id)
    if feature is None:
        raise common.UsageError(f"unknown feature {feature_id}")
    if feature["status"] != "done" or not feature.get("verified_commit"):
        raise common.UsageError(f"{feature_id} is not verified; only verified tests are frozen")
    data = read_lock(cfg)
    added: list[str] = []
    for raw in paths:
        rel = Path(raw).as_posix()
        if not common.glob_match(rel, f"tests/features/test_{feature_id}_*.py"):
            raise common.UsageError(f"{rel} is not a test file of {feature_id}")
        if not (root / rel).is_file():
            raise common.UsageError(f"{rel} does not exist")
        digest = file_hash(root, rel)
        existing = data["frozen"].get(rel)
        if existing is not None:
            if existing["sha256"] != digest:
                raise common.HarnessError(f"{rel} is already frozen with a different hash")
            continue
        data["frozen"][rel] = {"sha256": digest, "feature": feature_id}
        added.append(rel)
    write_lock(cfg, data)
    return added


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="integrity.py",
        description="Integrity lock for protected files. Exit 0 ok, 1 check failed, 2 usage.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="compare protected files against the lock")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument(
        "--lifecycle",
        action="store_true",
        help="before gate 2 on a change branch, planner edits are pending, not failures",
    )
    p_status = sub.add_parser("status", help="human summary of the lock")
    p_status.add_argument("--json", action="store_true")
    sub.add_parser("lock", help="owner only: record hashes of all protected files")
    p_freeze = sub.add_parser("freeze", help="add frozen hashes for a verified feature's tests")
    p_freeze.add_argument("--feature", required=True)
    p_freeze.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)

    root = common.find_root()
    cfg = common.load_config(root)

    if args.command == "check" and args.lifecycle:
        life = classify(root, cfg)
        if args.json:
            common.emit_json(life.to_json())
        else:
            mode = f"lenient for change {life.change}" if life.lenient else "strict"
            print(
                f"integrity ({mode}, branch {life.branch or 'unknown'}): {'ok' if life.ok else 'FAILED'}"
            )
            for line in life.blocking:
                print("  blocking: " + line)
            for line in life.pending_gate2:
                print("  pending gate 2: " + line)
            if not life.ok:
                print(
                    "Restore the blocking files, or (owner only) run integrity.py lock after review."
                )
        return common.EXIT_OK if life.ok else common.EXIT_FAILED
    if args.command == "check":
        result = check(root, cfg)
        if args.json:
            common.emit_json(result.to_json())
        elif result.ok:
            print("integrity: ok")
        else:
            print("integrity: protected files differ from harness/protected.lock")
            for line in result.lines():
                print("  " + line)
            print("Restore the files, or (owner only) run integrity.py lock after review.")
        return common.EXIT_OK if result.ok else common.EXIT_FAILED
    if args.command == "status":
        result = check(root, cfg)
        data = read_lock(cfg)
        summary = {
            "ok": result.ok,
            "locked_files": len(data["files"]),
            "frozen_tests": len(data["frozen"]),
            "problems": result.lines(),
        }
        if args.json:
            common.emit_json(summary)
        else:
            state = "ok" if result.ok else f"{len(result.lines())} problem(s)"
            print(
                f"integrity: {state}; {summary['locked_files']} locked files, "
                f"{summary['frozen_tests']} frozen tests"
            )
            for line in result.lines():
                print("  " + line)
        return common.EXIT_OK
    if args.command == "lock":
        data = lock(root, cfg)
        print(f"locked {len(data['files'])} files and {len(data['frozen'])} frozen tests")
        print("Commit the lock with the trailer 'Harness-Lock: owner'.")
        return common.EXIT_OK
    if args.command == "freeze":
        added = freeze(root, cfg, args.feature, args.paths)
        print(f"froze {len(added)} file(s) for {args.feature}")
        return common.EXIT_OK
    return common.EXIT_USAGE


if __name__ == "__main__":
    sys.exit(common.run_main(main))
