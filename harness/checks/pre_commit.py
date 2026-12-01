"""Pre-commit checks (installed by init.sh through core.hooksPath = harness/git-hooks).

Fast checks that protect every commit, the owner's manual commits included:
  - integrity lock, lifecycle-aware: before gate 2 on a change branch, planner edits are
    pending, everything else must match harness/protected.lock
  - ruff check and ruff format --check on staged Python files
  - progress.md is append-only (staged content starts with the committed content)
  - secret and personal data scan of staged content (including the private denylist)

Exit codes: 0 ok, 1 a check failed.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common

TOOLS = Path(sys.executable).parent


def staged_files(root: Path) -> list[str]:
    out = common.git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [name for name in out.split("\0") if name]


def progress_problems(root: Path) -> list[str]:
    head = common.head_commit(root)
    before = common.show_file(root, head, common.PROGRESS) if head else None
    after = common.show_file(root, "", common.PROGRESS)
    if before is None or after is None:
        return []
    if not after.startswith(before.rstrip("\n")):
        return [
            "progress.md is append-only: earlier lines were changed or removed; only append new blocks"
        ]
    return []


def main() -> int:
    root = common.find_root()
    cfg = common.load_config(root)
    problems: list[str] = []
    integrity = common.load_harness_module("integrity")
    life = integrity.classify(root, cfg)
    if not life.ok:
        problems.append(
            "integrity lock differs:\n    "
            + "\n    ".join(life.blocking)
            + "\n  (owner: review, then integrity.py lock)"
        )
    python = [name for name in staged_files(root) if name.endswith(".py")]
    if python:
        # --force-exclude: files passed explicitly still honor the configured excludes (docs/inputs)
        for args in (
            ["check", "--quiet", "--force-exclude"],
            ["format", "--check", "--quiet", "--force-exclude"],
        ):
            run = subprocess.run(
                [str(TOOLS / "ruff"), *args, *python],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            if run.returncode != 0:
                problems.append(f"ruff {args[0]} failed:\n{(run.stdout + run.stderr).strip()}")
    problems += progress_problems(root)
    scan = common.load_harness_module("checks/secret_scan")
    findings = scan.scan(root, staged=True)
    if findings:
        problems.append(
            "secret or personal data scan:\n    " + "\n    ".join(str(f) for f in findings)
        )
    if problems:
        print("pre-commit: commit refused\n- " + "\n- ".join(problems), file=sys.stderr)
        return common.EXIT_FAILED
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
