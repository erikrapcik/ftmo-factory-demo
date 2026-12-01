"""Secret and personal data scan (INV-006, INV-017).

Usage:
  secret_scan.py [--staged] [--json]

Scans tracked and untracked, non-ignored files (or only staged content with --staged) for:
  - common secret formats (private keys, cloud, GitHub, Slack, Anthropic, OpenAI, Telegram
    bot and Google API tokens, and generic key=value secrets);
  - personal data rules from harness/checks/personal_data_denylist.txt: `path:<glob>` lines
    forbid files at matching paths, `regex:<pattern>` lines forbid matching content;
  - a private denylist of literal strings (names, addresses) that must never be committed,
    read from $HARNESS_PRIVATE_DENYLIST or ~/.config/agent-harness/denylist.txt
    when present. It lives outside the repository because the list itself is personal; CI
    cannot see it. Matches are reported by entry number, never by content.

False positives go to harness/checks/secret_allowlist.txt as `<path glob>` or
`<path glob>:<rule id>` lines.

Exit codes: 0 clean, 1 findings, 2 usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common

RULES: tuple[tuple[str, str], ...] = (
    ("private-key", r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    ("aws-access-key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("github-token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    ("slack-token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    ("anthropic-key", r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    ("openai-key", r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b"),
    ("telegram-bot-token", r"\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b"),
    ("google-api-key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    (
        "generic-secret",
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"][A-Za-z0-9+/_\-]{20,}['\"]",
    ),
)
COMPILED = tuple((rule_id, re.compile(pattern)) for rule_id, pattern in RULES)
ALLOWLIST = "harness/checks/secret_allowlist.txt"
DENYLIST = "harness/checks/personal_data_denylist.txt"
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}"


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def private_denylist() -> list[str]:
    explicit = os.environ.get("HARNESS_PRIVATE_DENYLIST")
    path = Path(explicit) if explicit else Path.home() / ".config/agent-harness/denylist.txt"
    return [entry.lower() for entry in read_lines(path)]


def allowed(path: str, rule: str, allowlist: list[str]) -> bool:
    for entry in allowlist:
        glob, _, rule_id = entry.partition(":")
        if common.glob_match(path, glob) and (not rule_id or rule_id == rule):
            return True
    return False


def contents(root: Path, staged: bool) -> Iterator[tuple[str, str]]:
    if staged:
        names = common.git(
            root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"
        ).split("\0")
        for name in filter(None, names):
            blob = subprocess.run(
                ["git", "show", f":{name}"], cwd=root, capture_output=True, check=False
            ).stdout
            if len(blob) <= MAX_BYTES and b"\0" not in blob:
                yield name, blob.decode("utf-8", errors="replace")
        return
    for name in common.repo_files(root):
        path = root / name
        if path.stat().st_size > MAX_BYTES:
            continue
        data = path.read_bytes()
        if b"\0" not in data:
            yield name, data.decode("utf-8", errors="replace")


def scan(root: Path, staged: bool = False) -> list[Finding]:
    allowlist = read_lines(root / ALLOWLIST)
    deny = read_lines(root / DENYLIST)
    deny_paths = [line[5:].strip() for line in deny if line.startswith("path:")]
    deny_regex = [
        (f"personal-data:{i}", re.compile(line[6:].strip()))
        for i, line in enumerate(deny, 1)
        if line.startswith("regex:")
    ]
    private = private_denylist()
    findings: list[Finding] = []
    for name, text in contents(root, staged):
        if name in (ALLOWLIST, DENYLIST):
            continue
        for glob in deny_paths:
            if common.glob_match(name, glob):
                findings.append(Finding(name, 1, f"personal-data-path ({glob}) INV-017"))
        lowered = text.lower()
        for number, line in enumerate(text.splitlines(), start=1):
            for rule_id, pattern in (*COMPILED, *deny_regex):
                if pattern.search(line) and not allowed(name, rule_id, allowlist):
                    invariant = "INV-017" if rule_id.startswith("personal-data") else "INV-006"
                    findings.append(Finding(name, number, f"{rule_id} {invariant}"))
        for index, entry in enumerate(private, start=1):
            if entry in lowered:
                line = lowered[: lowered.index(entry)].count("\n") + 1
                findings.append(Finding(name, line, f"private denylist entry #{index} INV-017"))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="secret_scan.py", description="Secret and personal data scan."
    )
    parser.add_argument(
        "--staged", action="store_true", help="scan staged content only (pre-commit)"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    findings = scan(common.find_root(), args.staged)
    if args.json:
        common.emit_json([{"path": f.path, "line": f.line, "rule": f.rule} for f in findings])
    else:
        for finding in findings:
            print(f"finding: {finding}")
        print(f"secret scan: {'clean' if not findings else f'{len(findings)} finding(s)'}")
        if findings:
            print(f"Remove the data, or add a false positive to {ALLOWLIST}.")
    return common.EXIT_FAILED if findings else common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
