"""Harness health check.

Usage:
  doctor.py [--json]

Each check reports OK, WARN or FAIL. Exit 1 if any check fails.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_session
import architecture
import common
import integrity

Check = tuple[str, str, str]  # (status, name, detail)


def local_settings_problems(root: Path) -> list[str]:
    """Problems in .claude/settings.local.json that would weaken the harness."""
    path = root / ".claude/settings.local.json"
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f".claude/settings.local.json is unreadable: {exc}"]
    problems: list[str] = []
    if data.get("disableAllHooks"):
        problems.append(".claude/settings.local.json sets disableAllHooks")
    if isinstance(data.get("env"), dict) and "HARNESS_ROLE" in data["env"]:
        problems.append(".claude/settings.local.json sets env.HARNESS_ROLE")
    return problems


def adoption_pending(root: Path, cfg: common.Config) -> str:
    """A template copy or update not yet adopted by the owner, or "" (lock differences are
    then expected until `harness/adopt.py` runs)."""
    answers = root / ".copier-answers.yml"
    if not answers.exists():
        return ""
    match = re.search(r"(?m)^_commit:\s*(\S+)", answers.read_text(encoding="utf-8"))
    version = match.group(1).strip("'\"") if match else ""
    adopted = str(integrity.read_lock(cfg).get("template", ""))
    if version and version != adopted:
        return (
            f"template {version} is not adopted yet (lock: {adopted or 'none'}); "
            "the owner runs HARNESS_ROLE=owner .venv/bin/python harness/adopt.py"
        )
    return ""


def run_checks(root: Path) -> list[Check]:
    cfg = common.load_config(root)
    checks: list[Check] = []

    def add(name: str, func: Callable[[], tuple[str, str]]) -> None:
        try:
            status, detail = func()
        except Exception as exc:  # a broken check must not hide the others
            status, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        checks.append((status, name, detail))

    def venv() -> tuple[str, str]:
        python = root / str(cfg.get("python"))
        if not python.exists():
            return "FAIL", f"{python} is missing; run ./init.sh"
        out = subprocess.run(
            [str(python), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        version_file = root / ".python-version"
        expected = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else ""
        return (
            ("OK", f"{python.relative_to(root)} is Python {out}")
            if out == expected
            else (
                "FAIL",
                f"{python} is Python {out or '?'}, expected {expected or '?'} (.python-version)",
            )
        )

    def uv() -> tuple[str, str]:
        found = shutil.which("uv")
        return ("OK", found) if found else ("FAIL", "uv not found; brew install uv")

    def hooks_path() -> tuple[str, str]:
        if not (root / "harness/git-hooks").is_dir():
            return "OK", "no harness/git-hooks yet"
        value = common.git(root, "config", "--get", "core.hooksPath", check=False).strip()
        return (
            ("OK", value)
            if value == "harness/git-hooks"
            else ("WARN", "core.hooksPath is not harness/git-hooks; run ./init.sh")
        )

    def features() -> tuple[str, str]:
        document = common.load_features(root)
        errors = common.validate_features(root, document)
        if errors:
            return "FAIL", "; ".join(errors[:5])
        return "OK", f"{len(document['features'])} entries valid"

    def specs() -> tuple[str, str]:
        index = common.load_specs(root)
        if index.errors:
            return "FAIL", "; ".join(index.errors[:5])
        return "OK", f"{len(index.requirements)} requirements parse"

    def lock() -> tuple[str, str]:
        result = integrity.check(root, cfg)
        if result.ok:
            return "OK", "protected files match the lock"
        pending = adoption_pending(root, cfg)
        if pending:
            return "WARN", pending
        return "FAIL", "; ".join(result.lines()[:5])

    def local_settings() -> tuple[str, str]:
        problems = local_settings_problems(root)
        return ("FAIL", "; ".join(problems)) if problems else ("OK", "no harmful local settings")

    def questions() -> tuple[str, str]:
        return "OK", f"{len(common.open_questions(root))} open question(s)"

    def claude() -> tuple[str, str]:
        found = agent_session.resolve_claude()
        return (
            ("OK", found)
            if found
            else ("WARN", "claude not found (HARNESS_CLAUDE_BIN, PATH, ~/.local/bin)")
        )

    def role() -> tuple[str, str]:
        value = common.current_role()
        return ("OK", value) if value else ("WARN", "HARNESS_ROLE is not set (undeclared session)")

    def product_architecture() -> tuple[str, str]:
        decl, problems = architecture.load_or_empty(root)
        if problems:
            return "FAIL", "; ".join(problems[:5])
        src_dir = str(cfg.get("src_dir"))
        arch = cfg.data.get("architecture", {})
        hints = architecture.hints(
            root,
            src_dir,
            str(arch.get("prompts_dir", f"{src_dir}/agent/prompts")),
            str(cfg.data.get("evals", {}).get("target", "")),
        )
        # Undeclared packages fail the architecture tests (check_all); here they only warn, so
        # ./init.sh still works between `copier update` and the owner's declaration.
        if hints:
            return "WARN", "; ".join(hints)
        if decl.empty:
            return "OK", "no layers declared yet; the first change declares them"
        later = architecture.not_created(root, src_dir, decl)
        return "OK", (
            " > ".join(decl.order)
            + (f"; adapters {decl.adapters}" if decl.adapters else "")
            + ("; LLM use declared" if decl.llm else "; no LLM use")
            + (f"; not created yet: {', '.join(later)}" if later else "")
        )

    def version() -> tuple[str, str]:
        path = root / "harness/VERSION"
        return (
            ("OK", path.read_text(encoding="utf-8").strip())
            if path.exists()
            else ("FAIL", "harness/VERSION is missing")
        )

    for name, func in (
        ("python", venv),
        ("uv", uv),
        ("git hooks", hooks_path),
        ("feature list", features),
        ("specs", specs),
        ("architecture", product_architecture),
        ("integrity lock", lock),
        ("local settings", local_settings),
        ("questions", questions),
        ("claude cli", claude),
        ("role", role),
        ("harness version", version),
    ):
        add(name, func)
    return checks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="doctor.py", description="Harness health check.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    checks = run_checks(common.find_root())
    failed = any(status == "FAIL" for status, _, _ in checks)
    if args.json:
        common.emit_json([{"status": s, "check": n, "detail": d} for s, n, d in checks])
    else:
        for status, name, detail in checks:
            print(f"{status:<4} {name:<16} {detail}")
        print("doctor: " + ("FAILED" if failed else "ok"))
    return common.EXIT_FAILED if failed else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
