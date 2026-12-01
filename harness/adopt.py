"""Adopt a template version after `copier copy` or `copier update` (owner only).

Usage:
  adopt.py [--yes] [--no-commit] [--json]
  adopt.py --bootstrap        first adoption of a fresh copy only (./init.sh --bootstrap)

The harness comes from a Copier template. A copy or an update changes protected files, so the
integrity lock no longer matches. This script is the owner's single step after either:

  1. reads the template version from `.copier-answers.yml` (`_commit`, for example v1.4.0);
  2. refuses while merge conflicts are left (conflict markers or `*.rej` files);
  3. refuses when the update touched project state (gate record, feature list, specs,
     changes, acceptance and feature tests, eval scenarios and fixtures): a template never
     owns those files, so such a difference means a bad merge or an unrelated edit;
  4. refuses when the update removed `[project.scripts]` entries from pyproject.toml (the
     template stopped rendering them in 2.0.0; the product's entry points are project state);
  5. prints what config/architecture.toml still has to declare (packages in src/ that it does
     not name, signs of LLM use); the architecture tests fail until it does;
  6. shows the protected files that differ from the lock and asks for confirmation;
  7. re-locks (`integrity.py lock`) and records the version in the lock (`template`);
  8. commits everything with the trailers `Harness-Lock: owner` and
     `Harness-Template: <version>`.

`--bootstrap` is the step `./init.sh --bootstrap` (and the Copier task after `copier copy
--trust`) runs: it implies `--yes`, does nothing when this template version is already adopted,
and refuses when the project was adopted before. After `copier update` the owner reviews the
diff and runs adopt.py without it; an update is never adopted automatically.

`harness/audit.py` reads the `Harness-Template` trailer and the lock's `template` field to
name the harness version a change was built with. Nothing here runs code from the template.

Exit codes: 0 ok, 1 a check failed, 2 usage error or not owner.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import architecture
import common
import integrity

ANSWERS = ".copier-answers.yml"
TRAILER = "Harness-Template"

# Paths a template never writes after the first copy (copier.yml `_skip_if_exists` and the
# folders the template does not ship). Template-owned files inside these folders are listed
# in TEMPLATE_OWNED_STATE_EXCEPTIONS.
PROJECT_STATE = (
    "harness/approvals.json",
    "feature_list.json",
    "specs/**",
    "changes/**",
    "tests/acceptance/**",
    "tests/features/**",
    "evals/scenarios/**",
    "evals/fixtures/**",
)
TEMPLATE_OWNED_STATE_EXCEPTIONS = (
    "specs/README.md",
    "specs/_conventions.md",
    "changes/README.md",
    "changes/_templates/**",
    "tests/acceptance/.gitkeep",
    "tests/features/.gitkeep",
    "evals/scenarios/.gitkeep",
    "evals/fixtures/.gitkeep",
)
CONFLICT = re.compile(r"^(<<<<<<< |>>>>>>> )", re.M)


@dataclass
class Plan:
    version: str
    source: str
    harness_version: str
    first_adoption: bool
    differences: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "source": self.source,
            "harness_version": self.harness_version,
            "first_adoption": self.first_adoption,
            "differences": self.differences,
            "problems": self.problems,
            "warnings": self.warnings,
        }


def read_answers(root: Path) -> dict[str, str]:
    """Top-level scalar keys of the Copier answers file (stdlib only, no YAML parser)."""
    path = root / ANSWERS
    if not path.exists():
        raise common.UsageError(f"{ANSWERS} is missing: this project was not created by Copier")
    answers: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z_][\w]*):\s*(.*?)\s*$", line)
        if match:
            answers[match.group(1)] = match.group(2).strip("'\"")
    return answers


def is_project_state(rel: str) -> bool:
    if any(common.glob_match(rel, pattern) for pattern in TEMPLATE_OWNED_STATE_EXCEPTIONS):
        return False
    return any(common.glob_match(rel, pattern) for pattern in PROJECT_STATE)


def has_head(root: Path) -> bool:
    return common.git_ok(root, "rev-parse", "--verify", "-q", "HEAD")


def conflicts(root: Path) -> list[str]:
    found: list[str] = []
    for rel in common.repo_files(root):
        if rel.endswith(".rej"):
            found.append(f"{rel}: rejected hunk file from copier update")
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if CONFLICT.search(text):
            found.append(f"{rel}: merge conflict markers")
    return found


def _scripts(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    return dict(document.get("project", {}).get("scripts", {}))


def removed_scripts(root: Path) -> list[str]:
    """`[project.scripts]` entries in HEAD that the working tree lost.

    Up to 1.4.0 the template rendered the product's command entry point; 2.0.0 does not, so a
    3-way merge removes an unchanged entry. The entry belongs to the product: restore it.
    """
    before = _scripts(common.show_file(root, "HEAD", "pyproject.toml"))
    path = root / "pyproject.toml"
    after = _scripts(path.read_text(encoding="utf-8") if path.exists() else None)
    return [
        f"pyproject.toml: the update removed [project.scripts] {name} = {target!r}; it belongs "
        "to the product, restore it before adopting"
        for name, target in sorted(before.items())
        if after.get(name) != target
    ]


def adopted_version(cfg: common.Config) -> str:
    return str(integrity.read_lock(cfg).get("template", ""))


def plan(root: Path, cfg: common.Config) -> Plan:
    answers = read_answers(root)
    version = answers.get("_commit", "")
    version_file = root / "harness/VERSION"
    harness_version = (
        version_file.read_text(encoding="utf-8").strip() if version_file.exists() else ""
    )
    first = not has_head(root) or not integrity.read_lock(cfg)["files"]
    result = Plan(version, answers.get("_src_path", ""), harness_version, first)
    if not version:
        result.problems.append(f"{ANSWERS} has no _commit (template version)")
    elif version.lstrip("v") != harness_version:
        result.warnings.append(
            f"template version {version} differs from harness/VERSION {harness_version or '?'}"
            " (an untagged template commit; fine for testing, not for a release)"
        )
    result.problems += conflicts(root)
    if not first:
        result.problems += removed_scripts(root)
    src_dir = str(cfg.get("src_dir"))
    arch = cfg.data.get("architecture", {})
    result.warnings += architecture.hints(
        root,
        src_dir,
        str(arch.get("prompts_dir", f"{src_dir}/agent/prompts")),
        str(cfg.data.get("evals", {}).get("target", "")),
    )
    check = integrity.check(root, cfg)
    for mark, paths in (("+", check.added), ("M", check.modified), ("-", check.removed)):
        for rel in paths:
            result.differences.append(f"{mark} {rel}")
            if not first and is_project_state(rel):
                result.problems.append(
                    f"{rel}: project state differs from the lock; a template update never "
                    "changes it (restore it, or commit it through its own workflow first)"
                )
    return result


def commit(root: Path, version: str, first: bool) -> str:
    common.git(root, "add", "-A")
    title = (
        f"harness: adopt template {version}"
        if not first
        else f"harness: initial adoption of template {version}"
    )
    message = f"{title}\n\nHarness-Lock: owner\n{TRAILER}: {version}\n"
    common.git(root, "commit", "-q", "-m", message)
    return common.git(root, "rev-parse", "--short", "HEAD").strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="adopt.py",
        description="Owner only: re-lock and commit after copier copy or copier update.",
    )
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--no-commit", action="store_true", help="lock only, do not commit")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="first adoption of a fresh copy only; never adopts an update",
    )
    args = parser.parse_args(argv)

    common.require_owner("adopt.py")
    root = common.find_root()
    cfg = common.load_config(root)
    result = plan(root, cfg)
    previous = adopted_version(cfg)
    if args.bootstrap:
        if previous and previous == result.version and not result.differences:
            print(f"adopt: template {previous} is already adopted; nothing to do")
            return common.EXIT_OK
        if not result.first_adoption:
            raise common.UsageError(
                f"--bootstrap adopts only a fresh copy; this project adopted template "
                f"{previous or '?'} before. After an update, review the diff, then run "
                "HARNESS_ROLE=owner .venv/bin/python harness/adopt.py"
            )
        args.yes = True

    if not args.json:
        print(f"template {result.version or '?'} from {result.source or '?'}")
        print(f"previously adopted: {previous or 'none'}")
        for line in result.warnings:
            print("warning: " + line)
        print(f"{len(result.differences)} protected file(s) differ from the lock:")
        for line in result.differences:
            print("  " + line)
    if result.problems:
        if args.json:
            common.emit_json({**result.to_json(), "adopted": False})
        else:
            print("adopt: refused")
            for line in result.problems:
                print("  " + line)
        return common.EXIT_FAILED

    if not args.yes:
        if not sys.stdin.isatty():
            raise common.UsageError("confirmation needed: run in a terminal or pass --yes")
        answer = input(f"Lock these files and record template {result.version}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("adopt: cancelled")
            return common.EXIT_FAILED

    integrity.lock(root, cfg)
    data = integrity.read_lock(cfg)
    data["template"] = result.version
    integrity.write_lock(cfg, data)

    sha = None if args.no_commit else commit(root, result.version, result.first_adoption)
    if args.json:
        common.emit_json({**result.to_json(), "adopted": True, "commit": sha})
    else:
        print(f"adopt: locked {len(data['files'])} files, template {result.version}")
        if sha:
            print(f"adopt: committed {sha} ({TRAILER}: {result.version}, Harness-Lock: owner)")
        else:
            print(
                f"Commit with the trailers 'Harness-Lock: owner' and '{TRAILER}: {result.version}'."
            )
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
