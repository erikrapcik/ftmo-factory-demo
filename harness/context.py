"""Print the context pack for a feature: everything an agent needs, nothing more.

Usage:
  context.py <ID> [--json]

Contents: the feature entry, the full text of its requirements with scenarios, the area's
test-facing interface, linked ADRs (title and decision), the invariants, its acceptance test
names, the last progress entries mentioning it, and open questions referencing it.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import architecture
import common


def linked_adrs(root: Path, numbers: set[str]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for number in sorted(numbers):
        for path in sorted((root / "docs/adr").glob(f"{number}-*.md")):
            text = path.read_text(encoding="utf-8")
            title = re.search(r"^# (.+)$", text, re.M)
            status = re.search(r"^- Status: (.+)$", text, re.M)
            decision = common.level2_sections(text).get("Decision", "")
            result.append(
                {
                    "adr": number,
                    "title": title.group(1) if title else path.stem,
                    "status": status.group(1) if status else "unknown",
                    "decision": decision,
                }
            )
    return result


def invariants(root: Path) -> list[str]:
    path = root / "INVARIANTS.md"
    if not path.exists():
        return []
    rows: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("| INV-"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rows.append(f"{cells[0]}: {cells[1]} [{cells[3]}]")
    return rows


def architecture_lines(root: Path) -> list[str]:
    decl, problems = architecture.load_or_empty(root)
    if problems:
        return [f"INVALID {architecture.PATH}: {p}" for p in problems]
    lines = decl.summary()
    if decl.empty:
        lines.append(
            "no layers are declared yet: do not add a package to the product; if your feature "
            "needs one, write a question"
        )
    else:
        lines.append(
            "a package that is not declared fails the architecture tests; never add one, "
            "write a question instead"
        )
    return lines


def build_pack(root: Path, feature_id: str) -> dict[str, Any]:
    document = common.load_features(root)
    feature = common.features_by_id(document).get(feature_id)
    if feature is None:
        raise common.UsageError(f"unknown feature {feature_id}")
    index = common.load_specs(root)
    reqs = [index.requirements[r] for r in feature["reqs"] if r in index.requirements]
    missing = [r for r in feature["reqs"] if r not in index.requirements]
    areas = sorted({req.area for req in reqs})
    adr_numbers: set[str] = set()
    if feature["change"]:
        try:
            change = common.find_change(root, feature["change"])
            adr_numbers |= set(common.front_list(change.front, "adrs"))
        except common.UsageError:
            pass
    for req in reqs:
        adr_numbers |= set(re.findall(r"\bADR (\d{4})\b", req.text()))
    progress = [e.text for e in common.load_progress(root) if feature_id in e.text][-3:]
    questions = [q.text for q in common.open_questions(root) if feature_id in q.features]
    return {
        "feature": feature,
        "requirements": [req.text() for req in reqs],
        "missing_requirements": missing,
        "interfaces": {area: index.interfaces.get(area, []) for area in areas},
        "adrs": linked_adrs(root, adr_numbers),
        "architecture": architecture_lines(root),
        "invariants": invariants(root),
        "acceptance_tests": feature["acceptance_tests"],
        "progress": progress,
        "open_questions": questions,
    }


def render(pack: dict[str, Any]) -> str:
    feature = pack["feature"]
    out = [f"# Context pack: {feature['id']} {feature['title']}", ""]
    out += [
        "## Feature",
        f"- change: {feature['change']}  kind: {feature['kind']}  status: {feature['status']}  "
        f"priority: {feature['priority']}",
        f"- depends on: {', '.join(feature['depends_on']) or '-'}",
        f"- description: {feature['description']}",
        *(f"- verification: {v}" for v in feature["verification"]),
        f"- your own tests go in: tests/features/test_{feature['id']}_<topic>.py",
        "",
        "## Requirements",
    ]
    out += [*(text + "\n" for text in pack["requirements"])] or ["(none)"]
    if pack["missing_requirements"]:
        out.append(f"MISSING from specs/: {', '.join(pack['missing_requirements'])}")
    out += ["", "## Test-facing interface"]
    for area, items in pack["interfaces"].items():
        out.append(f"- {area}: " + (", ".join(items) or "(not declared)"))
    out += ["", "## Acceptance tests (read only)"]
    out += [f"- {node}" for node in pack["acceptance_tests"]] or ["- (none)"]
    out += ["", "## Linked ADRs"]
    for adr in pack["adrs"]:
        out += [f"### {adr['title']} ({adr['status']})", adr["decision"], ""]
    if not pack["adrs"]:
        out.append("(none)")
    out += ["", f"## Architecture ({architecture.PATH})"]
    out += [f"- {line}" for line in pack["architecture"]]
    out += ["", "## Invariants", *(f"- {row}" for row in pack["invariants"])]
    out += ["", "## Recent progress mentioning this feature"]
    out += pack["progress"] or ["(none)"]
    out += ["", "## Open questions referencing this feature"]
    out += pack["open_questions"] or ["(none)"]
    return "\n".join(out).rstrip() + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="context.py", description="Context pack for a feature.")
    parser.add_argument("feature")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    pack = build_pack(common.find_root(), args.feature)
    if args.json:
        common.emit_json(pack)
    else:
        print(render(pack), end="")
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
