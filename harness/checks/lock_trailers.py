"""Lock change check (D12): owner-only changes of harness/protected.lock need a trailer.

Usage:
  lock_trailers.py [--json]
  lock_trailers.py --commit-msg FILE     (commit-msg hook: checks the commit being made)

A change of the lock's `files` section, or a removed or rewritten `frozen` entry, is an owner
operation (integrity.py lock). Every commit making one must carry the trailer
`Harness-Lock: owner`. Adding frozen entries (verify_feature.py) needs no trailer.
History mode checks commits since the merge base with main (all commits if there is none).
The commit-msg mode also rejects a Harness-Lock trailer when HARNESS_ROLE is an agent role.

This is a lightweight safeguard, not proof of authorship (signed commits are an idea in the
backlog). Exit codes: 0 ok, 1 a check failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common

TRAILER = re.compile(r"(?mi)^Harness-Lock:\s*owner\s*$")


def load(text: str | None) -> dict[str, Any]:
    if not text:
        return {"files": {}, "frozen": {}}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"files": {"<unparseable>": text[:40]}, "frozen": {}}
    return {"files": data.get("files", {}), "frozen": data.get("frozen", {})}


def owner_only_change(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    if before["files"] != after["files"]:
        reasons.append("the files section changed")
    for path, entry in before["frozen"].items():
        if path not in after["frozen"]:
            reasons.append(f"frozen entry removed: {path}")
        elif after["frozen"][path] != entry:
            reasons.append(f"frozen entry rewritten: {path}")
    return reasons


def check_history(root: Path, cfg: common.Config) -> list[str]:
    base = common.merge_base(root, cfg.main_branch)
    if common.head_commit(root) is None:
        return []
    rev_range = f"{base}..HEAD" if base else "HEAD"
    commits = common.git(root, "rev-list", "--reverse", rev_range, "--", cfg.lock_rel).split()
    errors: list[str] = []
    for sha in commits:
        parent = common.git(root, "rev-parse", "-q", "--verify", f"{sha}^", check=False).strip()
        before = load(common.show_file(root, parent, cfg.lock_rel) if parent else None)
        after = load(common.show_file(root, sha, cfg.lock_rel))
        reasons = owner_only_change(before, after)
        message = common.git(root, "log", "-1", "--format=%B", sha)
        if reasons and not TRAILER.search(message):
            subject = message.splitlines()[0] if message else ""
            errors.append(
                f"{sha[:10]} '{subject}': {'; '.join(reasons)} without 'Harness-Lock: owner'"
            )
    return errors


def check_commit_message(root: Path, cfg: common.Config, message_file: Path) -> list[str]:
    message = message_file.read_text(encoding="utf-8")
    errors: list[str] = []
    role = common.current_role()
    if TRAILER.search(message) and role is not None and role != "owner":
        errors.append(f"only the owner writes the Harness-Lock trailer (HARNESS_ROLE={role})")
    head = common.head_commit(root)
    before = load(common.show_file(root, head, cfg.lock_rel) if head else None)
    staged = common.show_file(root, "", cfg.lock_rel)  # ":path" is the index
    after = load(staged) if staged is not None else before
    reasons = owner_only_change(before, after)
    if reasons and not TRAILER.search(message):
        errors.append(
            f"{cfg.lock_rel}: {'; '.join(reasons)}. Add the trailer: git commit --trailer 'Harness-Lock: owner'"
        )
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lock_trailers.py", description="Owner-only lock changes need a trailer."
    )
    parser.add_argument(
        "--commit-msg", type=Path, help="check the commit message file of the commit being made"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    cfg = common.load_config(root)
    errors = (
        check_commit_message(root, cfg, args.commit_msg)
        if args.commit_msg
        else check_history(root, cfg)
    )
    if args.json:
        common.emit_json({"ok": not errors, "errors": errors})
    else:
        for error in errors:
            print(f"error: {error}")
        print(f"lock trailers: {'ok' if not errors else 'FAILED'}")
    return common.EXIT_FAILED if errors else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
