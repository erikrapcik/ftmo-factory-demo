"""Static security scan of product code with bandit (harness 1.4.0).

Usage:
  security_scan.py [--json] [PATH...]

Runs bandit over the product source (`[tool.harness] src_dir`, or the given paths) and
fails on findings at or above the blocking severity, `[tool.harness.verify]
security_severity` ("high" by default; "medium" or "low" make it stricter, "off" disables
the scan). Lower findings are printed as information only. Ruff's `S` rules already run on
every file; bandit adds its severity and confidence ratings and checks ruff does not cover.

A deliberate exception is marked in code with `# nosec <test id>` and a reason, and is seen
by the reviewer like every other diff.

Exit codes: 0 no blocking finding, 1 blocking findings or bandit failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common

LEVELS = {"low": 1, "medium": 2, "high": 3}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    test_id: str
    severity: str
    confidence: str
    text: str

    def __str__(self) -> str:
        return (
            f"{self.path}:{self.line}: {self.test_id} severity {self.severity.lower()}, "
            f"confidence {self.confidence.lower()}: {self.text}"
        )


def blocking_level(cfg: common.Config) -> str:
    level = str(cfg.verify.get("security_severity", "high")).lower()
    if level != "off" and level not in LEVELS:
        raise common.UsageError(
            f"[tool.harness.verify] security_severity must be off, low, medium or high, not {level}"
        )
    return level


def run_bandit(root: Path, paths: Sequence[str]) -> list[Finding]:
    """Bandit findings of every severity; raises HarnessError when bandit itself fails."""
    existing = [p for p in paths if (root / p).exists()]
    if not existing:
        return []
    proc = subprocess.run(
        [sys.executable, "-m", "bandit", "-r", *existing, "-f", "json", "-q"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if "No module named bandit" in proc.stderr:
        raise common.HarnessError("bandit is not installed in .venv; run ./init.sh")
    try:
        report: dict[str, Any] = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise common.HarnessError(
            f"bandit output is not JSON ({exc}): {proc.stderr.strip()[-500:]}"
        ) from exc
    errors = report.get("errors") or []
    if errors:
        raise common.HarnessError(f"bandit could not scan: {errors[:3]}")
    return [
        Finding(
            path=Path(str(r.get("filename", "?"))).as_posix().removeprefix("./"),
            line=int(r.get("line_number", 0)),
            test_id=str(r.get("test_id", "?")),
            severity=str(r.get("issue_severity", "UNDEFINED")),
            confidence=str(r.get("issue_confidence", "UNDEFINED")),
            text=str(r.get("issue_text", "")),
        )
        for r in report.get("results", [])
    ]


def scan(
    root: Path, cfg: common.Config, paths: Sequence[str] = ()
) -> tuple[list[Finding], list[Finding]]:
    """(blocking, informational) findings."""
    level = blocking_level(cfg)
    if level == "off":
        return [], []
    targets = list(paths) or [str(cfg.get("src_dir"))]
    findings = run_bandit(root, targets)
    threshold = LEVELS[level]
    blocking = [f for f in findings if LEVELS.get(f.severity.lower(), 0) >= threshold]
    info = [f for f in findings if f not in blocking]
    return blocking, info


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="security_scan.py", description="Static security scan of product code (bandit)."
    )
    parser.add_argument("paths", nargs="*", help="paths to scan (default: [tool.harness] src_dir)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    cfg = common.load_config(root)
    level = blocking_level(cfg)
    blocking, info = scan(root, cfg, args.paths)
    if args.json:
        common.emit_json(
            {
                "blocking_severity": level,
                "blocking": [f.__dict__ for f in blocking],
                "info": [f.__dict__ for f in info],
            }
        )
    elif level == "off":
        print("security scan: off ([tool.harness.verify] security_severity)")
    else:
        for finding in blocking:
            print(f"blocking: {finding}")
        for finding in info:
            print(f"info: {finding}")
        print(
            f"security scan: {len(blocking)} blocking finding(s) at severity {level} or above, "
            f"{len(info)} below"
        )
        if blocking:
            print(
                "Fix the code. A justified exception gets `# nosec <test id>` with a reason; "
                "the reviewer checks it."
            )
    return common.EXIT_FAILED if blocking else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
