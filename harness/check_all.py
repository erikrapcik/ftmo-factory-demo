"""Everything CI runs, runnable locally: `.venv/bin/python harness/check_all.py`.

Usage:
  check_all.py [--steps a,b,...] [--list] [--json]

Runs every step (it does not stop at the first failure, so one run shows all problems) and
exits 1 if any step failed. Steps:
  ruff, format, pyright, imports, pytest, integrity, trace, change, secrets, security, lock,
  docs, and once config/architecture.toml declares LLM use: prompts, evals
`imports` runs the layer contracts derived from config/architecture.toml
(checks/layers.py). `change` runs only on a change branch. Without declared LLM use the steps
`prompts` and `evals` do not exist (INV-009, INV-010 and INV-013 are not active), so they are
neither run nor listed. Tools are taken from the interpreter's environment (.venv).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import architecture
import common

HARNESS = Path(__file__).resolve().parent
TOOLS = Path(sys.executable).parent
PY = sys.executable


@dataclass
class Result:
    name: str
    status: str  # ok, failed, skipped
    seconds: float
    output: str


def command(*args: str) -> Callable[[Path], tuple[str, str]]:
    def run(root: Path) -> tuple[str, str]:
        proc = subprocess.run(list(args), cwd=root, capture_output=True, text=True, check=False)
        return ("ok" if proc.returncode == 0 else "failed"), (proc.stdout + proc.stderr).strip()

    return run


def change_step(root: Path) -> tuple[str, str]:
    cfg = common.load_config(root)
    change = common.change_for_branch(root, common.resolve_branch(root), cfg.branch_prefix)
    if change is None:
        return "skipped", "not on a change branch"
    return command(PY, str(HARNESS / "change.py"), "validate", change.number)(root)


def evals_step(root: Path) -> tuple[str, str]:
    runner = root / "evals/run_evals.py"
    if not runner.exists():
        return "skipped", "evals/run_evals.py does not exist yet"
    return command(PY, str(runner), "--offline")(root)


CORE_STEPS: dict[str, Callable[[Path], tuple[str, str]]] = {
    "ruff": command(str(TOOLS / "ruff"), "check", "."),
    "format": command(str(TOOLS / "ruff"), "format", "--check", "."),
    "pyright": command(str(TOOLS / "pyright")),
    "imports": command(PY, str(HARNESS / "checks/layers.py")),
    "pytest": command(PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
    "integrity": command(PY, str(HARNESS / "integrity.py"), "check", "--lifecycle"),
    "trace": command(PY, str(HARNESS / "trace.py"), "--strict"),
    "change": change_step,
    "secrets": command(PY, str(HARNESS / "checks/secret_scan.py")),
    "security": command(PY, str(HARNESS / "checks/security_scan.py")),
    "lock": command(PY, str(HARNESS / "checks/lock_trailers.py")),
    "docs": command(PY, str(HARNESS / "gen_docs.py"), "--check"),
}
LLM_STEPS: dict[str, Callable[[Path], tuple[str, str]]] = {
    "prompts": command(PY, str(HARNESS / "checks/prompt_versions.py")),
    "evals": evals_step,
}


def steps_for(root: Path) -> dict[str, Callable[[Path], tuple[str, str]]]:
    """The steps of this repository: the LLM steps exist only with declared LLM use."""
    decl, _ = architecture.load_or_empty(root)
    return {**CORE_STEPS, **LLM_STEPS} if decl.llm else dict(CORE_STEPS)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check_all.py", description="Everything CI runs.")
    parser.add_argument("--steps", help="comma-separated subset of steps")
    parser.add_argument("--list", action="store_true", help="list the steps and exit")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    steps = steps_for(root)
    if args.list:
        print("\n".join(steps))
        return common.EXIT_OK
    names = [s.strip() for s in args.steps.split(",")] if args.steps else list(steps)
    inactive = [n for n in names if n in LLM_STEPS and n not in steps]
    if inactive:
        raise common.UsageError(
            f"step(s) {', '.join(inactive)} not active: {architecture.PATH} declares no LLM use"
        )
    unknown = [n for n in names if n not in steps]
    if unknown:
        raise common.UsageError(f"unknown step(s): {', '.join(unknown)}")
    results: list[Result] = []
    for name in names:
        start = time.monotonic()
        if not args.json:
            print(f"--> {name}", flush=True)
        status, output = steps[name](root)
        results.append(Result(name, status, round(time.monotonic() - start, 1), output))
        if status == "failed" and not args.json:
            print("\n".join(output.splitlines()[-40:]))
    failed = [r for r in results if r.status == "failed"]
    if args.json:
        common.emit_json([r.__dict__ for r in results])
    else:
        print("\ncheck_all summary")
        for r in results:
            print(f"  {r.status.upper():<7} {r.name:<10} {r.seconds:>6.1f}s")
        print(
            f"check_all: {'FAILED (' + ', '.join(r.name for r in failed) + ')' if failed else 'ok'}"
        )
    return common.EXIT_FAILED if failed else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
