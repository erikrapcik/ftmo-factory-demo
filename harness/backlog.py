"""Backlog helper: the only way for non-owner roles to add entries to feature_list.json.

Usage:
  backlog.py add-idea "<title>" [--description TEXT] [--kind feature|fix|refactor|harness]
  backlog.py list [--status STATUS] [--json]

An idea has status `idea`, no change and no tests. Ideas become buildable only through a
change (changes/README.md). Idea entries are excluded from the integrity lock, so adding one
never requires the owner.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common


def add_idea(root: Path, title: str, description: str, kind: str) -> dict[str, Any]:
    document = common.load_features(root)
    errors = common.validate_features(root, document)
    if errors:
        raise common.HarnessError("feature_list.json is invalid:\n  " + "\n  ".join(errors))
    entry: dict[str, Any] = {
        "id": common.next_feature_id(document),
        "title": title.strip(),
        "change": None,
        "kind": kind,
        "priority": 100,
        "depends_on": [],
        "reqs": [],
        "description": (description or title).strip(),
        "verification": [],
        "acceptance_tests": [],
        "evals": [],
        "status": "idea",
        "blocked_by": None,
        "passes": False,
        "verified_at": None,
        "verified_commit": None,
        "added": common.today(),
    }
    document["features"].append(entry)
    errors = common.validate_features(root, document)
    if errors:
        raise common.UsageError("the idea is invalid:\n  " + "\n  ".join(errors))
    common.save_features(root, document)
    return entry


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="backlog.py", description="Add ideas to and list the backlog in feature_list.json."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_add = sub.add_parser("add-idea", help="append an idea entry")
    p_add.add_argument("title")
    p_add.add_argument("--description", default="")
    p_add.add_argument(
        "--kind", default="feature", choices=["feature", "fix", "refactor", "harness"]
    )
    p_list = sub.add_parser("list", help="list backlog entries")
    p_list.add_argument("--status")
    p_list.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()

    if args.command == "add-idea":
        if not args.title.strip():
            raise common.UsageError("the title must not be empty")
        entry = add_idea(root, args.title, args.description, args.kind)
        print(f"added idea {entry['id']}: {entry['title']}")
        return common.EXIT_OK
    features = common.load_features(root)["features"]
    if args.status:
        features = [f for f in features if f["status"] == args.status]
    if args.json:
        common.emit_json(features)
    else:
        for feature in features:
            print(
                f"{feature['id']}  {feature['status']:<8} {feature['change'] or '-':<24} {feature['title']}"
            )
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
