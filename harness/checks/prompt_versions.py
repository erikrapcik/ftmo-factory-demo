"""Prompt version check (INV-013).

Usage:
  prompt_versions.py [--json]

Every prompt file in the prompts directory ([tool.harness.architecture] prompts_dir) needs
front matter `name`, `version` (semver X.Y.Z), `inputs` and `output_schema`. Compared with
the merge base with main: a changed body without a higher version fails, a lower version
fails. A changed prompt without an eval run noted in the current change's review.md warns.

INV-013 is active only once config/architecture.toml declares LLM use; before that the script
reports "not active" and exits 0 (check_all does not register it at all).

Exit codes: 0 ok (warnings allowed), 1 a check failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import architecture
import common

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
REQUIRED = ("name", "version", "inputs", "output_schema")
EVAL_NOTE = re.compile(r"(?i)\beval(s|uation)?\b[^\n]*\b(run|ran|results?|baseline)\b")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)


def prompts_dir(cfg: common.Config) -> str:
    arch = cfg.data.get("architecture", {})
    return str(arch.get("prompts_dir", f"src/{cfg.get('package')}/agent/prompts")).rstrip("/")


def parse(text: str, rel: str, report: Report) -> tuple[tuple[int, int, int] | None, str]:
    try:
        front, body = common.parse_front_matter(text)
    except common.HarnessError as exc:
        report.errors.append(f"{rel}: {exc}")
        return None, text
    for key in REQUIRED:
        if key not in front:
            report.errors.append(f"{rel}: front matter lacks '{key}'")
    match = SEMVER.match(str(front.get("version", "")))
    if not match:
        report.errors.append(f"{rel}: version {front.get('version')!r} is not semver X.Y.Z")
        return None, body
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))), body


def check(root: Path, cfg: common.Config) -> Report:
    report = Report()
    folder = prompts_dir(cfg)
    current = {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted((root / folder).glob("*.md"))
    }
    base = common.merge_base(root, cfg.main_branch)
    previous: dict[str, str] = {}
    if base:
        for rel in common.files_at(root, base, folder):
            if rel.endswith(".md"):
                text = common.show_file(root, base, rel)
                if text is not None:
                    previous[rel] = text
    for rel, text in current.items():
        version, body = parse(text, rel, report)
        if rel not in previous or version is None:
            if rel not in previous:
                report.changed.append(rel)
            continue
        scratch = Report()
        old_version, old_body = parse(previous[rel], rel, scratch)
        if old_version is None:
            continue
        if version < old_version:
            report.errors.append(
                f"{rel}: version went down from {'.'.join(map(str, old_version))} to {'.'.join(map(str, version))}"
            )
        if body != old_body:
            report.changed.append(rel)
            if version <= old_version:
                report.errors.append(
                    f"{rel}: the prompt text changed but its version did not increase (INV-013)"
                )
        elif version != old_version:
            report.changed.append(rel)
    if report.changed:
        change = common.change_for_branch(root, common.current_branch(root), cfg.branch_prefix)
        review = (
            (change.dir / "review.md").read_text(encoding="utf-8")
            if change and (change.dir / "review.md").exists()
            else ""
        )
        if not EVAL_NOTE.search(review):
            report.warnings.append(
                f"prompts changed ({', '.join(report.changed)}) but the change's review.md notes no eval run (INV-013)"
            )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prompt_versions.py", description="Prompt version check (INV-013)."
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    if not architecture.load_or_empty(root)[0].llm:
        message = f"INV-013 not active: {architecture.PATH} declares no LLM use"
        if args.json:
            common.emit_json(
                {"ok": True, "active": False, "errors": [], "warnings": [], "changed": []}
            )
        else:
            print(f"prompt versions: {message}")
        return common.EXIT_OK
    report = check(root, common.load_config(root))
    if args.json:
        common.emit_json(
            {
                "ok": not report.errors,
                "active": True,
                "errors": report.errors,
                "warnings": report.warnings,
                "changed": report.changed,
            }
        )
    else:
        for error in report.errors:
            print(f"error: {error}")
        for warning in report.warnings:
            print(f"warning: {warning}")
        print(
            f"prompt versions: {'ok' if not report.errors else 'FAILED'} ({len(report.changed)} changed)"
        )
    return common.EXIT_FAILED if report.errors else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
