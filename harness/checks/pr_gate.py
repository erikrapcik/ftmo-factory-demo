"""Pull request gate: a PR to main must come from a change branch whose change is implemented.

Usage:
  pr_gate.py [--branch NAME]      (default: common.resolve_branch: the local branch, or in
                                   GitHub Actions GITHUB_HEAD_REF / GITHUB_REF)

The bootstrap branch (harness/bootstrap) is accepted when change 0000 exists as a
retroactive, implemented harness change. In both cases `change.py validate` must pass. Exit codes: 0 ok, 1 gate failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common

BOOTSTRAP_BRANCH = "harness/bootstrap"


def validation_errors(root: Path, cfg: common.Config, change: common.Change) -> list[str]:
    change_module = common.load_harness_module("change")
    result = change_module.validate(root, cfg, change)
    return [f"change.py validate {change.number}: {error}" for error in result.errors]


def gate(root: Path, cfg: common.Config, branch: str) -> list[str]:
    if branch == BOOTSTRAP_BRANCH:
        changes = [c for c in common.list_changes(root) if c.number == "0000"]
        if not changes:
            return ["the bootstrap PR needs changes/0000-harness/ (retroactive harness change)"]
        change = changes[0]
        if change.front.get("retroactive") is not True or change.status not in (
            "implemented",
            "merged",
        ):
            return [f"{change.id} must be retroactive and implemented (is {change.status})"]
        return validation_errors(root, cfg, change)
    if not branch.startswith(cfg.branch_prefix):
        return [
            f"PRs to {cfg.main_branch} come only from {cfg.branch_prefix}NNNN-<slug> branches, not {branch}"
        ]
    change = common.change_for_branch(root, branch, cfg.branch_prefix)
    if change is None:
        return [f"{branch} has no matching folder in changes/"]
    if change.status not in ("implemented", "merged"):
        return [
            f"{change.id} is {change.status}; run change.py close {change.number} before opening the PR"
        ]
    return validation_errors(root, cfg, change)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pr_gate.py", description="Gate for pull requests to main."
    )
    parser.add_argument("--branch")
    args = parser.parse_args(argv)
    root = common.find_root()
    cfg = common.load_config(root)
    branch = args.branch or common.resolve_branch(root) or ""
    errors = gate(root, cfg, branch)
    for error in errors:
        print(f"error: {error}")
    print(f"pr gate ({branch}): {'ok' if not errors else 'FAILED'}")
    return common.EXIT_FAILED if errors else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
