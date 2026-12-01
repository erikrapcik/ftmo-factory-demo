"""Requirement traceability: requirement <-> acceptance test <-> feature.

Usage:
  trace.py [--area AREA ...] [--strict] [--json]

Gaps (any gap makes --strict exit 1):
  - a spec file does not parse
  - an active requirement has no acceptance test marker
  - an acceptance test marker references an unknown or retired requirement
  - a buildable feature has no requirements or references an unknown requirement
  - a requirement of a done feature is not covered by one of that feature's acceptance tests

Requirements are identified only by ID, so splitting or merging spec files never changes
the result.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common


@dataclass
class Report:
    rows: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def _strip_params(node_id: str) -> str:
    return node_id.split("[", 1)[0]


def build_report(root: Path, areas: Sequence[str] | None = None) -> Report:
    report = Report()
    index = common.load_specs(root)
    retired = common.retired_ids(root)
    markers = common.scan_markers(root)
    document = common.load_features(root)
    wanted = set(areas or [])

    def in_scope(req_id: str) -> bool:
        return not wanted or req_id.split("-")[1] in wanted

    report.gaps.extend(index.errors)
    tests_by_req: dict[str, list[str]] = {}
    for test in markers:
        for req_id in test.reqs:
            tests_by_req.setdefault(req_id, []).append(test.node_id)
            if req_id in retired:
                report.gaps.append(f"{test.node_id} references retired requirement {req_id}")
            elif req_id not in index.requirements:
                report.gaps.append(f"{test.node_id} references unknown requirement {req_id}")

    features_by_req: dict[str, list[str]] = {}
    marker_reqs = {test.node_id: set(test.reqs) for test in markers}
    for feature in document["features"]:
        if feature["status"] in ("idea", "dropped", "retired"):
            continue
        if not feature["reqs"]:
            report.gaps.append(f"{feature['id']} has no requirements")
        for req_id in feature["reqs"]:
            features_by_req.setdefault(req_id, []).append(feature["id"])
            if req_id not in index.requirements:
                report.gaps.append(f"{feature['id']} references unknown requirement {req_id}")
        if feature["status"] == "done":
            covered: set[str] = set()
            for node in feature["acceptance_tests"]:
                covered |= marker_reqs.get(_strip_params(node), set())
            for req_id in feature["reqs"]:
                if req_id not in covered and in_scope(req_id):
                    report.gaps.append(
                        f"{req_id} of done feature {feature['id']} is not covered by its acceptance tests"
                    )

    active = index.active_ids()
    for req_id, req in sorted(index.requirements.items()):
        if not in_scope(req_id):
            continue
        tests = tests_by_req.get(req_id, [])
        if req_id in active and not tests:
            report.gaps.append(f"{req_id} has no acceptance test")
        report.rows.append(
            {
                "req": req_id,
                "title": req.title,
                "file": req.path,
                "active": req_id in active,
                "tests": tests,
                "features": features_by_req.get(req_id, []),
            }
        )
    report.gaps = list(dict.fromkeys(report.gaps))
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trace.py", description="Requirement coverage report.")
    parser.add_argument("--area", action="append", default=[], help="limit to an area code")
    parser.add_argument("--strict", action="store_true", help="exit 1 on any gap")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    report = build_report(root, args.area)
    if args.json:
        common.emit_json({"rows": report.rows, "gaps": report.gaps})
    else:
        print(f"{'REQ':<16} {'tests':>5}  features  title")
        for row in report.rows:
            print(
                f"{row['req']:<16} {len(row['tests']):>5}  {','.join(row['features']) or '-':<8}  {row['title']}"
            )
        if not report.rows:
            print("(no requirements)")
        for gap in report.gaps:
            print(f"gap: {gap}")
        print(f"{len(report.rows)} requirement(s), {len(report.gaps)} gap(s)")
    return common.EXIT_FAILED if args.strict and report.gaps else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
