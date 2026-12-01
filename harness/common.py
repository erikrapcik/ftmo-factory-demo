"""Shared code for every harness script and hook.

Contents: repository root and configuration, roles and the permission matrix (as data),
git helpers, and parsers for the sources of truth (front matter, specs, feature list,
questions, progress log).

Harness code is stdlib-first (ADR 0003); `jsonschema` is imported lazily where needed.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Exit codes shared by all scripts
# ---------------------------------------------------------------------------

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

HARNESS_DIR = Path(__file__).resolve().parent


class HarnessError(Exception):
    """A check failed or a precondition is not met (exit code 1)."""


class UsageError(Exception):
    """Wrong usage or a blocked operation (exit code 2)."""


# ---------------------------------------------------------------------------
# Root and configuration
# ---------------------------------------------------------------------------


def find_root(start: Path | None = None) -> Path:
    """Return the repository root: HARNESS_ROOT if set, else the git top level of start/cwd."""
    env = os.environ.get("HARNESS_ROOT")
    if env:
        return Path(env).resolve()
    cwd = start or Path.cwd()
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise UsageError(f"not inside a git repository: {cwd}")
    return Path(result.stdout.strip()).resolve()


DEFAULT_CONFIG: dict[str, Any] = {
    # package and src_dir default to the [project] name (see load_config); never a product literal.
    "package": "",
    "src_dir": "",
    "python": ".venv/bin/python",
    "main_branch": "main",
    "change_branch_prefix": "change/",
    "lock_file": "harness/protected.lock",
    "pytest_cmd": ["uv", "run", "pytest"],
    "check_all_cmd": [".venv/bin/python", "harness/check_all.py"],
    "minor_max_reqs": 3,
    # Harness 2.1.0: an owner decision (change.py new with a brief, approve) starts the next
    # step in a new Terminal window (harness/launch.py); false only prints the command.
    "auto_start": True,
    "models": {"planner": "opus", "reviewer": "opus", "initializer": "sonnet", "coding": "sonnet"},
    "loop": {
        "max_sessions": 10,
        "max_turns": 80,
        "stall_limit": 3,
        "max_attempts": 3,
        "session_timeout_s": 3600,
        "initializer_change": "0002-skeleton",
    },
    "evals": {"target": ""},
    "verify": {
        "step_timeout_s": 900,
        # Harness 1.4.0: bandit blocks at this severity (off, low, medium, high).
        "security_severity": "high",
        # Harness 1.4.0: added plus deleted lines of one feature's commits; 0 means no cap.
        "max_diff_lines": 600,
        "diff_exclude": [
            "uv.lock",
            "progress.md",
            "harness/questions.md",
            "feature_list.json",
            "harness/protected.lock",
        ],
        "architecture_tests": "tests/architecture",
        "static": [
            {"name": "ruff check", "cmd": ["uv", "run", "ruff", "check", "."]},
            {"name": "ruff format", "cmd": ["uv", "run", "ruff", "format", "--check", "."]},
            {"name": "pyright", "cmd": ["uv", "run", "pyright"]},
            # Harness 2.0.0: contracts derived from config/architecture.toml (INV-007).
            {"name": "layers", "cmd": ["uv", "run", "python", "harness/checks/layers.py"]},
        ],
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)  # type: ignore[arg-type]
        else:
            merged[key] = value
    return merged


@dataclass(frozen=True)
class Config:
    root: Path
    data: dict[str, Any]

    def get(self, key: str) -> Any:
        return self.data[key]

    @property
    def main_branch(self) -> str:
        return str(self.data["main_branch"])

    @property
    def branch_prefix(self) -> str:
        return str(self.data["change_branch_prefix"])

    @property
    def lock_path(self) -> Path:
        return self.root / str(self.data["lock_file"])

    @property
    def lock_rel(self) -> str:
        return str(self.data["lock_file"])

    @property
    def verify(self) -> dict[str, Any]:
        return dict(self.data["verify"])


def load_config(root: Path) -> Config:
    pyproject = root / "pyproject.toml"
    tool: dict[str, Any] = {}
    project_name = ""
    if pyproject.exists():
        with pyproject.open("rb") as handle:
            document = tomllib.load(handle)
        tool = document.get("tool", {}).get("harness", {})
        project_name = str(document.get("project", {}).get("name", ""))
    data = _merge(DEFAULT_CONFIG, tool)
    if not data["package"]:
        data["package"] = re.sub(r"[^A-Za-z0-9_]", "_", project_name).lower()
    if not data["src_dir"] and data["package"]:
        data["src_dir"] = f"src/{data['package']}"
    return Config(root=root, data=data)


def now_utc() -> str:
    return _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()


def today() -> str:
    return _dt.date.today().isoformat()


# ---------------------------------------------------------------------------
# Roles and the permission matrix
# ---------------------------------------------------------------------------

ROLES: tuple[str, ...] = ("owner", "planner", "initializer", "coding", "reviewer")
AGENT_ROLES: tuple[str, ...] = ("planner", "initializer", "coding", "reviewer")


def current_role() -> str | None:
    """The declared role, or None for an undeclared session. Unknown values count as None."""
    value = os.environ.get("HARNESS_ROLE", "").strip()
    return value if value in ROLES else None


def require_owner(action: str) -> None:
    if current_role() != "owner":
        raise UsageError(f"{action} is owner only (HARNESS_ROLE=owner); this session is not owner")


@dataclass(frozen=True)
class Perm:
    """Access of one role to one rule's paths.

    mode: W write, R read only, S only through harness scripts, WB write on a change branch.
    only: if set, writes are allowed only for paths matching one of these globs.
    new_only: writes are allowed only for files that do not exist yet.
    no_volatile: writes must not change volatile feature fields (checked by guard_edit).
    """

    mode: str
    note: str = ""
    only: tuple[str, ...] = ()
    new_only: bool = False
    no_volatile: bool = False

    def display(self) -> str:
        base = {"W": "W", "R": "R", "S": "S", "WB": "W on change branch"}[self.mode]
        return f"{base} {self.note}".strip()


W = Perm("W")
R = Perm("R")
S = Perm("S")
WB = Perm("WB")


@dataclass(frozen=True)
class Rule:
    label: str
    patterns: tuple[str, ...]
    perms: dict[str, Perm]
    invariant: str
    instead: str
    frozen: bool | None = None  # None: any; True: only frozen paths; False: only non-frozen


_ASK = "If you believe this file must change, add a question to harness/questions.md."

PERMISSION_MATRIX: tuple[Rule, ...] = (
    Rule(
        "`progress.md`, `harness/questions.md`",
        ("progress.md", "harness/questions.md"),
        {"owner": W, "planner": W, "initializer": W, "coding": W, "reviewer": W},
        "INV-005",
        "",
    ),
    Rule(
        "`tests/features/**` (frozen)",
        ("tests/features/**",),
        {"owner": W, "planner": R, "initializer": R, "coding": R, "reviewer": R},
        "INV-001",
        "Frozen feature tests define verified behavior. " + _ASK,
        frozen=True,
    ),
    Rule(
        "`tests/features/**` (not frozen)",
        ("tests/features/**",),
        {"owner": W, "planner": R, "initializer": W, "coding": W, "reviewer": R},
        "INV-001",
        _ASK,
        frozen=False,
    ),
    Rule(
        "`src/**`",
        ("src/**",),
        {"owner": W, "planner": R, "initializer": W, "coding": W, "reviewer": R},
        "INV-014",
        "Planners and reviewers describe code changes in specs or review.md, they do not write code.",
    ),
    Rule(
        "`tests/acceptance/**`",
        ("tests/acceptance/**",),
        {"owner": W, "planner": WB, "initializer": R, "coding": R, "reviewer": R},
        "INV-001",
        "Acceptance tests are owner-approved behavior. " + _ASK,
    ),
    Rule(
        "`evals/scenarios/**`, `evals/fixtures/**`",
        ("evals/scenarios/**", "evals/fixtures/**"),
        {"owner": W, "planner": WB, "initializer": R, "coding": R, "reviewer": R},
        "INV-001",
        "Eval scenarios and fixtures are owner-approved. " + _ASK,
    ),
    Rule(
        "`specs/**`",
        ("specs/**",),
        {"owner": W, "planner": WB, "initializer": R, "coding": R, "reviewer": R},
        "INV-014",
        "Specs change only through a change on its branch. " + _ASK,
    ),
    Rule(
        "`config/**`",
        ("config/**",),
        {"owner": W, "planner": WB, "initializer": R, "coding": R, "reviewer": R},
        "INV-001",
        "Behavior and architecture configuration (`config/`, including "
        "`config/architecture.toml`) is owner-approved. " + _ASK,
    ),
    Rule(
        "`deploy/**`",
        ("deploy/**",),
        {"owner": W, "planner": R, "initializer": W, "coding": W, "reviewer": R},
        "INV-014",
        "Planners and reviewers describe deployment changes in specs or review.md.",
    ),
    Rule(
        "`changes/**`",
        ("changes/**",),
        {
            "owner": W,
            "planner": W,
            "initializer": R,
            "coding": R,
            "reviewer": Perm("W", "only `review.md`", only=("changes/*/review.md",)),
        },
        "INV-014",
        "Changes are written by the planner and the owner. " + _ASK,
    ),
    Rule(
        "`feature_list.json`",
        ("feature_list.json",),
        {
            "owner": W,
            "planner": Perm("W", "(never volatile fields)", no_volatile=True),
            "initializer": S,
            "coding": S,
            "reviewer": R,
        },
        "INV-002",
        "Use harness/verify_feature.py to verify a feature and harness/backlog.py to add an idea.",
    ),
    Rule(
        "`docs/adr/**`",
        ("docs/adr/**",),
        {
            "owner": W,
            "planner": Perm("W", "(new files, status proposed)", new_only=True),
            "initializer": R,
            "coding": R,
            "reviewer": R,
        },
        "INV-016",
        "ADRs are proposed by planners as new files and accepted by the owner.",
    ),
    Rule(
        "`docs/build-log.md`",
        ("docs/build-log.md",),
        {"owner": W, "planner": R, "initializer": R, "coding": R, "reviewer": R},
        "INV-015",
        "The build log is the owner's narrative.",
    ),
    Rule(
        "`harness/logs/**`, `harness/state/**`",
        ("harness/logs/**", "harness/state/**"),
        {"owner": W, "planner": S, "initializer": S, "coding": S, "reviewer": S},
        "INV-015",
        "Logs and state are written by harness scripts and hooks only.",
    ),
    Rule(
        "`INVARIANTS.md`, `CLAUDE.md`, `README.md`, `pyproject.toml`, `uv.lock`, `init.sh`, "
        "`harness/**`, `.claude/**` (including `settings.local.json`), `.github/**`",
        (
            "INVARIANTS.md",
            "CLAUDE.md",
            "README.md",
            "pyproject.toml",
            "uv.lock",
            "init.sh",
            "harness/**",
            ".claude/**",
            ".github/**",
        ),
        {"owner": W, "planner": R, "initializer": R, "coding": R, "reviewer": R},
        "INV-015",
        "Harness files are owner only. " + _ASK,
    ),
    Rule(
        "everything else (docs, `evals/` code, `tests/architecture/`, `tests/harness/`, "
        "`tests/conftest.py`, ...)",
        ("**",),
        {"owner": W, "planner": R, "initializer": R, "coding": R, "reviewer": R},
        "INV-015",
        "Paths not listed in the permission matrix are owner only. " + _ASK,
    ),
)

_GLOB_CACHE: dict[str, re.Pattern[str]] = {}


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a path glob (`**` any depth, `*` and `?` within one segment) to a regex."""
    cached = _GLOB_CACHE.get(pattern)
    if cached is not None:
        return cached
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    compiled = re.compile("^" + "".join(out) + "$")
    _GLOB_CACHE[pattern] = compiled
    return compiled


def glob_match(path: str, pattern: str) -> bool:
    return bool(glob_to_regex(pattern).match(path))


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule: Rule
    perm: Perm
    reason: str

    @property
    def invariant(self) -> str:
        return self.rule.invariant


def match_rule(path: str, *, frozen: bool) -> Rule:
    for rule in PERMISSION_MATRIX:
        if rule.frozen is not None and rule.frozen != frozen:
            continue
        if any(glob_match(path, pattern) for pattern in rule.patterns):
            return rule
    raise AssertionError("the permission matrix ends with a catch-all rule")


def is_change_branch(branch: str | None, prefix: str = "change/") -> bool:
    return bool(branch) and str(branch).startswith(prefix)


def decide(
    role: str | None,
    path: str,
    *,
    branch: str | None,
    frozen: bool = False,
    exists: bool = True,
    branch_prefix: str = "change/",
) -> Decision:
    """Decide whether `role` may write the repository-relative posix `path` directly.

    An undeclared role (None) may write exactly what a coding agent may write (ADR 0007).
    """
    rule = match_rule(path, frozen=frozen)
    effective = role if role in ROLES else "coding"
    perm = rule.perms[effective]
    who = role or "an undeclared session"

    def deny(why: str) -> Decision:
        message = f"{rule.invariant}: {who} may not write {path} ({why})."
        if rule.instead:
            message += " " + rule.instead
        return Decision(False, rule, perm, message)

    if role == "owner":
        return Decision(True, rule, perm, "owner")
    if perm.mode == "R":
        return deny(f"{rule.label} is read only for this role")
    if perm.mode == "S":
        return deny(f"{rule.label} is written only through harness scripts")
    if perm.mode == "WB" and not is_change_branch(branch, branch_prefix):
        return deny(f"{rule.label} may be written only on a change branch")
    if perm.only and not any(glob_match(path, pattern) for pattern in perm.only):
        return deny(f"this role may write only {', '.join(perm.only)} under {rule.label}")
    if perm.new_only and exists:
        return deny(f"this role may only add new files under {rule.label}")
    return Decision(True, rule, perm, "allowed")


def is_protected(path: str) -> bool:
    """A file a coding agent may not write directly (frozen tests are handled separately)."""
    return match_rule(path, frozen=False).perms["coding"].mode != "W"


def render_permission_table() -> str:
    lines = [
        "| Path | " + " | ".join(ROLES) + " |",
        "|---|" + "---|" * len(ROLES),
    ]
    for rule in PERMISSION_MATRIX:
        cells = [rule.perms[role].display() for role in ROLES]
        lines.append(f"| {rule.label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------


def git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise HarnessError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def git_ok(root: Path, *args: str) -> bool:
    return (
        subprocess.run(["git", *args], cwd=root, capture_output=True, check=False).returncode == 0
    )


def resolve_branch(root: Path, env: dict[str, str] | None = None) -> str | None:
    """The branch a check runs for (change 0001, design "Branch resolution").

    1. the local branch when HEAD is attached (environment variables are then ignored);
    2. with a detached HEAD in GitHub Actions (GITHUB_ACTIONS=true), GITHUB_HEAD_REF when
       non-empty (pull request runs);
    3. with a detached HEAD in GitHub Actions, GITHUB_REF when it starts with refs/heads/ (push runs);
    4. otherwise None (unknown, so callers apply the strict rule).
    """
    local = current_branch(root)
    if local:
        return local
    source = os.environ if env is None else env
    if source.get("GITHUB_ACTIONS", "").strip().lower() != "true":
        return None  # CI variables are trusted only inside GitHub Actions
    head_ref = source.get("GITHUB_HEAD_REF", "").strip()
    if head_ref:
        return head_ref
    ref = source.get("GITHUB_REF", "").strip()
    if ref.startswith("refs/heads/") and len(ref) > len("refs/heads/"):
        return ref[len("refs/heads/") :]
    return None


def current_branch(root: Path) -> str | None:
    name = git(root, "branch", "--show-current", check=False).strip()
    return name or None


def head_commit(root: Path) -> str | None:
    out = git(root, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    return out or None


def is_clean(root: Path) -> bool:
    return git(root, "status", "--porcelain").strip() == ""


def dirty_files(root: Path) -> list[str]:
    return [line[3:] for line in git(root, "status", "--porcelain").splitlines() if line]


def repo_files(root: Path) -> list[str]:
    """Tracked and untracked, non-ignored files, as sorted posix paths."""
    out = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    return sorted({name for name in out.split("\0") if name and (root / name).is_file()})


def merge_base(root: Path, main_branch: str) -> str | None:
    if not git_ok(root, "rev-parse", "--verify", "-q", main_branch):
        return None
    out = git(root, "merge-base", "HEAD", main_branch, check=False).strip()
    return out or None


def show_file(root: Path, rev: str, path: str) -> str | None:
    result = subprocess.run(
        ["git", "show", f"{rev}:{path}"], cwd=root, capture_output=True, text=True, check=False
    )
    return result.stdout if result.returncode == 0 else None


def files_at(root: Path, rev: str, prefix: str) -> list[str]:
    out = git(root, "ls-tree", "-r", "--name-only", rev, "--", prefix, check=False)
    return [line for line in out.splitlines() if line]


def changed_files(root: Path, base: str) -> list[str]:
    """Files that differ between `base` and the working tree, including untracked files."""
    changed = set(git(root, "diff", "--name-only", base).split())
    others = git(root, "ls-files", "--others", "--exclude-standard").split()
    return sorted(changed | set(others))


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


# ---------------------------------------------------------------------------
# Front matter (restricted YAML subset, see specs/_conventions.md)
# ---------------------------------------------------------------------------

FrontValue = str | int | bool | None | list[str]


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _parse_scalar(raw: str) -> FrontValue:
    value = raw.strip()
    if value in ("", "null", "~"):
        return None
    if value in ("true", "false"):
        return value == "true"
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def parse_front_matter(text: str) -> tuple[dict[str, FrontValue], str]:
    """Split `text` into (front matter, body). Raises HarnessError on malformed front matter."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise HarnessError("missing front matter (first line must be ---)")
    data: dict[str, FrontValue] = {}
    for index in range(1, len(lines)):
        line = lines[index].rstrip("\n")
        if line.strip() == "---":
            return data, "".join(lines[index + 1 :])
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([a-z][a-z0-9_]*):(.*)", line)
        if not match:
            raise HarnessError(f"front matter line {index + 1} is not 'key: value': {line!r}")
        key, raw = match.group(1), match.group(2).strip()
        if key in data:
            raise HarnessError(f"front matter key {key!r} appears twice")
        if raw.startswith("["):
            if not raw.endswith("]"):
                raise HarnessError(f"front matter list for {key!r} must be on one line")
            inner = raw[1:-1].strip()
            # List items stay strings (IDs such as 0001 must keep their leading zeros).
            items = [_unquote(item.strip()) for item in inner.split(",")] if inner else []
            data[key] = items
        else:
            data[key] = _parse_scalar(raw)
    raise HarnessError("front matter is not closed with ---")


def _format_scalar(value: FrontValue) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(value) + "]"
    return str(value)


def render_front_matter(data: dict[str, FrontValue], body: str) -> str:
    lines = ["---"] + [f"{key}: {_format_scalar(value)}" for key, value in data.items()] + ["---"]
    return "\n".join(lines) + "\n" + body


def update_front_matter(path: Path, **updates: FrontValue) -> None:
    data, body = parse_front_matter(path.read_text(encoding="utf-8"))
    data.update(updates)
    path.write_text(render_front_matter(data, body), encoding="utf-8")


# ---------------------------------------------------------------------------
# Markdown sections
# ---------------------------------------------------------------------------


def level2_sections(body: str) -> dict[str, str]:
    """Map of level-2 heading to its content (until the next level-2 heading)."""
    sections: dict[str, str] = {}
    current: str | None = None
    buffer: list[str] = []
    in_code = False
    for line in body.splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if not in_code and line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = line[3:].strip()
            buffer = []
        elif current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections


def markdown_table_rows(text: str) -> list[list[str]]:
    """Data rows of the first Markdown table in `text` (header and separator skipped)."""
    rows: list[list[str]] = []
    table_lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    for index, line in enumerate(table_lines):
        if index < 2:
            continue
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


# ---------------------------------------------------------------------------
# Specs
# ---------------------------------------------------------------------------

REQ_ID_RE = re.compile(r"^REQ-([A-Z]+)-(\d{3})$")
_REQ_HEADING = re.compile(r"^### (REQ-[A-Z]+-\d{3}): (.+?)\s*$")
_SCENARIO_HEADING = re.compile(r"^#### Scenario: (.+?)\s*$")
_STEP = re.compile(r"^- (GIVEN|WHEN|THEN|AND) (.+?)\s*$")


@dataclass(frozen=True)
class Scenario:
    name: str
    steps: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Requirement:
    id: str
    title: str
    statement: str
    details: str
    scenarios: tuple[Scenario, ...]
    path: str
    line: int

    @property
    def area(self) -> str:
        match = REQ_ID_RE.match(self.id)
        return match.group(1) if match else ""

    def normalized(self) -> str:
        """Canonical text used to detect behavior changes, independent of file and whitespace."""

        def norm(text: str) -> str:
            return " ".join(text.split())

        parts = [norm(self.title), norm(self.statement), norm(self.details)]
        for scenario in self.scenarios:
            parts.append(norm(scenario.name))
            parts.extend(f"{kind} {norm(text)}" for kind, text in scenario.steps)
        return "\n".join(parts)

    def text(self) -> str:
        out = [f"### {self.id}: {self.title}", self.statement]
        if self.details:
            out.append(self.details)
        for scenario in self.scenarios:
            out.append(f"#### Scenario: {scenario.name}")
            out.extend(f"- {kind} {text}" for kind, text in scenario.steps)
        return "\n".join(out)


@dataclass
class SpecFile:
    path: str
    front: dict[str, FrontValue]
    requirements: list[Requirement]
    interface: list[str] | None
    errors: list[str] = field(default_factory=list)


def _check_steps(req_id: str, name: str, steps: list[tuple[str, str]]) -> list[str]:
    errors: list[str] = []
    order = {"GIVEN": 0, "WHEN": 1, "THEN": 2}
    seen: set[str] = set()
    last = -1
    for kind, _ in steps:
        if kind == "AND":
            if last < 0:
                errors.append(f"{req_id} scenario {name!r}: AND before any GIVEN/WHEN/THEN")
            continue
        if order[kind] < last:
            errors.append(f"{req_id} scenario {name!r}: {kind} after a later step kind")
        last = max(last, order[kind])
        seen.add(kind)
    for kind in ("GIVEN", "WHEN", "THEN"):
        if kind not in seen:
            errors.append(f"{req_id} scenario {name!r}: missing {kind}")
    return errors


def parse_spec(text: str, path: str) -> SpecFile:
    errors: list[str] = []
    try:
        front, body = parse_front_matter(text)
    except HarnessError as exc:
        return SpecFile(path, {}, [], None, [f"{path}: {exc}"])
    body_offset = text.count("\n") - body.count("\n")
    lines = body.splitlines()
    requirements: list[Requirement] = []
    interface: list[str] | None = None
    i = 0
    in_code = False
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            i += 1
            continue
        if line.strip() == "## Test-facing interface":
            interface = []
            i += 1
            while i < len(lines) and not lines[i].startswith("#"):
                item = re.match(r"^- `([^`]+)`", lines[i].strip())
                if item:
                    interface.append(item.group(1))
                i += 1
            continue
        heading = _REQ_HEADING.match(line)
        if line.startswith("### ") and not heading:
            errors.append(f"{path}:{body_offset + i + 1}: malformed requirement heading {line!r}")
        if not heading:
            i += 1
            continue
        req_id, title = heading.group(1), heading.group(2)
        start_line = body_offset + i + 1
        i += 1
        block: list[str] = []
        while i < len(lines) and not re.match(r"^#{2,3} ", lines[i]):
            block.append(lines[i])
            i += 1
        paragraphs: list[str] = []
        scenarios: list[Scenario] = []
        current: list[str] = []
        scenario_name: str | None = None
        steps: list[tuple[str, str]] = []

        def close_paragraph(current: list[str], paragraphs: list[str]) -> None:
            if current:
                paragraphs.append(" ".join(part.strip() for part in current))
                current.clear()

        for raw in block:
            scenario = _SCENARIO_HEADING.match(raw)
            if scenario:
                close_paragraph(current, paragraphs)
                if scenario_name is not None:
                    scenarios.append(Scenario(scenario_name, tuple(steps)))
                scenario_name, steps = scenario.group(1), []
                continue
            if scenario_name is not None:
                step = _STEP.match(raw.strip())
                if step:
                    steps.append((step.group(1), step.group(2)))
                elif raw.strip():
                    errors.append(f"{path}: {req_id} scenario {scenario_name!r}: bad step {raw!r}")
                continue
            if raw.strip():
                current.append(raw)
            else:
                close_paragraph(current, paragraphs)
        close_paragraph(current, paragraphs)
        if scenario_name is not None:
            scenarios.append(Scenario(scenario_name, tuple(steps)))
        statement = paragraphs[0] if paragraphs else ""
        details = "\n\n".join(paragraphs[1:])
        if len(re.findall(r"\bSHALL\b", statement)) != 1:
            errors.append(f"{path}: {req_id}: the statement must contain SHALL exactly once")
        if re.search(r"\bSHOULD\b", statement):
            errors.append(f"{path}: {req_id}: do not use SHOULD")
        if not scenarios:
            errors.append(f"{path}: {req_id}: at least one scenario is required")
        names = [scenario.name for scenario in scenarios]
        if len(names) != len(set(names)):
            errors.append(f"{path}: {req_id}: scenario names must be unique")
        for scenario in scenarios:
            errors.extend(
                f"{path}: {e}" for e in _check_steps(req_id, scenario.name, list(scenario.steps))
            )
        requirements.append(
            Requirement(req_id, title, statement, details, tuple(scenarios), path, start_line)
        )
    area = front.get("area")
    if not isinstance(area, str) or not re.fullmatch(r"[A-Z]+", area):
        errors.append(f"{path}: front matter 'area' must be uppercase letters")
    if front.get("status") not in ("active", "retired"):
        errors.append(f"{path}: front matter 'status' must be active or retired")
    for req in requirements:
        if isinstance(area, str) and req.area != area:
            errors.append(f"{path}: {req.id} does not belong to area {area}")
    return SpecFile(path, front, requirements, interface, errors)


def spec_paths(names: Iterable[str]) -> list[str]:
    return sorted(
        name
        for name in names
        if name.startswith("specs/")
        and name.endswith(".md")
        and "/" not in name[len("specs/") :]
        and not Path(name).name.startswith("_")
        and Path(name).name != "README.md"
    )


@dataclass
class SpecIndex:
    files: list[SpecFile]
    requirements: dict[str, Requirement]
    interfaces: dict[str, list[str]]
    errors: list[str]

    def active_ids(self) -> set[str]:
        active: set[str] = set()
        for spec in self.files:
            if spec.front.get("status") == "active":
                active.update(req.id for req in spec.requirements)
        return active


def build_index(sources: Iterable[tuple[str, str]]) -> SpecIndex:
    files = [parse_spec(text, path) for path, text in sources]
    requirements: dict[str, Requirement] = {}
    interfaces: dict[str, list[str]] = {}
    errors: list[str] = []
    for spec in files:
        errors.extend(spec.errors)
        for req in spec.requirements:
            if req.id in requirements:
                errors.append(
                    f"{req.id} is defined twice ({requirements[req.id].path}, {spec.path})"
                )
            requirements[req.id] = req
        area = spec.front.get("area")
        if spec.interface is not None and isinstance(area, str):
            if area in interfaces:
                errors.append(f"area {area} declares its test-facing interface twice")
            interfaces[area] = spec.interface
    areas = {str(spec.front.get("area")) for spec in files if spec.front.get("status") == "active"}
    for area in sorted(areas):
        if area not in interfaces:
            errors.append(f"area {area} has no '## Test-facing interface' section")
    return SpecIndex(files, requirements, interfaces, errors)


def load_specs(root: Path) -> SpecIndex:
    names = [str(p.relative_to(root)) for p in (root / "specs").glob("*.md")]
    return build_index(
        (name, (root / name).read_text(encoding="utf-8")) for name in spec_paths(names)
    )


def load_specs_at(root: Path, rev: str) -> SpecIndex:
    sources: list[tuple[str, str]] = []
    for name in spec_paths(files_at(root, rev, "specs")):
        text = show_file(root, rev, name)
        if text is not None:
            sources.append((name, text))
    return build_index(sources)


def retired_ids(root: Path) -> dict[str, str]:
    """Map of retired requirement ID to the change that removed it."""
    path = root / "specs/_retired.md"
    if not path.exists():
        return {}
    retired: dict[str, str] = {}
    for row in markdown_table_rows(path.read_text(encoding="utf-8")):
        if len(row) >= 3 and REQ_ID_RE.match(row[0]):
            retired[row[0]] = row[2]
    return retired


# ---------------------------------------------------------------------------
# Feature list
# ---------------------------------------------------------------------------

FEATURE_LIST = "feature_list.json"
VOLATILE_FIELDS: tuple[str, ...] = (
    "passes",
    "verified_at",
    "verified_commit",
    "status",
    "blocked_by",
)


def load_features(root: Path) -> dict[str, Any]:
    return read_json(root / FEATURE_LIST)


def save_features(root: Path, document: dict[str, Any]) -> None:
    write_json(root / FEATURE_LIST, document)


def features_by_id(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {feature["id"]: feature for feature in document.get("features", [])}


def canonical_feature_list(document: dict[str, Any]) -> str:
    """Feature list without volatile fields and without idea entries (integrity lock input).

    Ideas may be added by any role through harness/backlog.py; status and verification fields
    are written by harness scripts. Everything else (titles, reqs, tests, dependencies,
    priorities, change membership) is protected.
    """
    features = [
        {key: value for key, value in feature.items() if key not in VOLATILE_FIELDS}
        for feature in document.get("features", [])
        if feature.get("status") != "idea"
    ]
    canonical = {key: value for key, value in document.items() if key != "features"}
    canonical["features"] = features
    return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def validate_features(root: Path, document: dict[str, Any]) -> list[str]:
    """Schema validation plus cross-entry rules."""
    import jsonschema

    schema = read_json(HARNESS_DIR / "schemas/feature_list.schema.json")
    validator = jsonschema.Draft202012Validator(schema)
    errors = [
        f"feature_list.json {'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
        for error in validator.iter_errors(document)
    ]
    if errors:
        return errors
    seen: set[str] = set()
    features = document["features"]
    ids = {feature["id"] for feature in features}
    for feature in features:
        if feature["id"] in seen:
            errors.append(f"{feature['id']} appears twice")
        seen.add(feature["id"])
        for dep in feature["depends_on"]:
            if dep not in ids:
                errors.append(f"{feature['id']} depends on unknown feature {dep}")
            if dep == feature["id"]:
                errors.append(f"{feature['id']} depends on itself")
    errors.extend(_dependency_cycles(features))
    del root
    return errors


def _dependency_cycles(features: Sequence[dict[str, Any]]) -> list[str]:
    graph = {feature["id"]: list(feature["depends_on"]) for feature in features}
    state: dict[str, int] = {}
    errors: list[str] = []

    def visit(node: str, trail: list[str]) -> None:
        state[node] = 1
        for dep in graph.get(node, []):
            if state.get(dep) == 1:
                errors.append("dependency cycle: " + " -> ".join([*trail, node, dep]))
            elif state.get(dep) is None and dep in graph:
                visit(dep, [*trail, node])
        state[node] = 2

    for node in graph:
        if state.get(node) is None:
            visit(node, [])
    return errors


def next_feature_id(document: dict[str, Any]) -> str:
    """Next free ID. Entries are never deleted (retired ideas keep theirs), so IDs are never reused."""
    numbers = [int(f["id"][1:]) for f in document.get("features", []) if f["id"][1:].isdigit()]
    return f"F{(max(numbers) + 1) if numbers else 1:03d}"


# ---------------------------------------------------------------------------
# Questions and progress
# ---------------------------------------------------------------------------

QUESTIONS = "harness/questions.md"
PROGRESS = "progress.md"


@dataclass(frozen=True)
class Question:
    id: str
    title: str
    status: str
    features: tuple[str, ...]
    text: str


def load_questions(root: Path) -> list[Question]:
    path = root / QUESTIONS
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    marker = text.find("<!-- Entries start below this line. -->")
    if marker >= 0:
        text = text[marker:]
    questions: list[Question] = []
    for block in re.split(r"(?m)^(?=## Q-\d{3,}:)", text):
        head = re.match(r"## (Q-\d{3,}): (.+)", block)
        if not head:
            continue
        status = re.search(r"(?m)^- Status: (\w+)", block)
        asked = re.search(r"(?m)^- Asked: (.+)$", block)
        features = tuple(re.findall(r"\bF\d{3,}\b", asked.group(1))) if asked else ()
        questions.append(
            Question(
                head.group(1),
                head.group(2).strip(),
                status.group(1) if status else "open",
                features,
                block.strip(),
            )
        )
    return questions


def open_questions(root: Path) -> list[Question]:
    return [q for q in load_questions(root) if q.status == "open"]


def next_question_id(root: Path) -> str:
    numbers = [int(q.id[2:]) for q in load_questions(root)]
    return f"Q-{(max(numbers) + 1) if numbers else 1:03d}"


@dataclass(frozen=True)
class ProgressEntry:
    header: str
    when: str
    role: str
    ref: str
    session: str
    text: str


def load_progress(root: Path) -> list[ProgressEntry]:
    path = root / PROGRESS
    if not path.exists():
        return []
    entries: list[ProgressEntry] = []
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?s)```.*?```", "", text)
    for block in re.split(r"(?m)^(?=## )", text):
        head = re.match(r"## (.+?) \| (\S+) \| (\S+) \| session (\S+)", block)
        if head:
            entries.append(
                ProgressEntry(
                    block.splitlines()[0],
                    head.group(1),
                    head.group(2),
                    head.group(3),
                    head.group(4),
                    block.strip(),
                )
            )
    return entries


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------

CHANGE_ID_RE = re.compile(r"^(\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)$")
CHANGE_CLASSES = ("fix", "minor", "major", "harness")
CHANGE_STATUSES = (
    "draft",
    "proposal-approved",
    "ready-for-gate-2",
    "approved",
    "implemented",
    "merged",
    "rejected",
    "withdrawn",
)


@dataclass
class Change:
    id: str
    dir: Path
    front: dict[str, FrontValue]
    body: str

    @property
    def number(self) -> str:
        return self.id[:4]

    @property
    def cls(self) -> str:
        return str(self.front.get("class"))

    @property
    def status(self) -> str:
        return str(self.front.get("status"))

    @property
    def branch(self) -> str:
        return f"change/{self.id}"


def load_change_dir(path: Path) -> Change:
    proposal = path / "proposal.md"
    if not proposal.exists():
        raise HarnessError(f"{path.name}: proposal.md is missing")
    front, body = parse_front_matter(proposal.read_text(encoding="utf-8"))
    return Change(path.name, path, front, body)


def list_changes(root: Path) -> list[Change]:
    base = root / "changes"
    if not base.exists():
        return []
    return [
        load_change_dir(path)
        for path in sorted(base.iterdir())
        if path.is_dir() and CHANGE_ID_RE.match(path.name)
    ]


def front_list(front: dict[str, FrontValue], key: str) -> list[str]:
    value = front.get(key)
    return [str(item) for item in value] if isinstance(value, list) else []


def find_change(root: Path, ref: str) -> Change:
    for change in list_changes(root):
        if ref in (change.id, change.number):
            return change
    raise UsageError(f"unknown change: {ref}")


def find_change_branch(root: Path, ref: str, prefix: str = "change/") -> str | None:
    """The local branch of change `ref` (NNNN or NNNN-slug), or None."""
    out = git(root, "branch", "--list", f"{prefix}*", "--format=%(refname:short)", check=False)
    for line in out.splitlines():
        name = line.strip()[len(prefix) :]
        if name == ref or name[:4] == ref:
            return line.strip()
    return None


def change_for_branch(root: Path, branch: str | None, prefix: str = "change/") -> Change | None:
    if not branch or not branch.startswith(prefix):
        return None
    change_id = branch[len(prefix) :]
    path = root / "changes" / change_id
    return load_change_dir(path) if path.exists() else None


APPROVALS = "harness/approvals.json"


def load_approvals(root: Path) -> dict[str, Any]:
    """The protected gate record (owner only, covered by the integrity lock)."""
    path = root / APPROVALS
    data = read_json(path) if path.exists() else {}
    data.setdefault("version", 1)
    data.setdefault("changes", {})
    return data


def approval(root: Path, change_id: str) -> dict[str, Any]:
    record = load_approvals(root)["changes"].get(change_id, {})
    return {
        "exists": change_id in load_approvals(root)["changes"],
        "opened": record.get("opened"),
        "gate1": record.get("gate1"),
        "gate2": record.get("gate2"),
        "implemented": record.get("implemented"),
        "final": record.get("final"),
        "retroactive": bool(record.get("retroactive", False)),
    }


def save_approval(root: Path, change_id: str, **fields: Any) -> None:
    data = load_approvals(root)
    record = data["changes"].setdefault(
        change_id,
        {"opened": None, "gate1": None, "gate2": None, "implemented": None, "final": None},
    )
    record.update(fields)
    data["changes"] = dict(sorted(data["changes"].items()))
    write_json(root / APPROVALS, data)


# ---------------------------------------------------------------------------
# Acceptance test markers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MarkedTest:
    node_id: str
    reqs: tuple[str, ...]


def _mark_reqs(node: Any) -> list[str]:
    import ast

    found: list[str] = []
    candidates = node.elts if isinstance(node, ast.List | ast.Tuple) else [node]
    for item in candidates:
        if (
            isinstance(item, ast.Call)
            and isinstance(item.func, ast.Attribute)
            and item.func.attr == "req"
            and isinstance(item.func.value, ast.Attribute)
            and item.func.value.attr == "mark"
        ):
            found.extend(
                arg.value
                for arg in item.args
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            )
    return found


def scan_markers(root: Path, test_dir: str = "tests/acceptance") -> list[MarkedTest]:
    """Find test functions and their `@pytest.mark.req(...)` markers by static analysis."""
    import ast

    results: list[MarkedTest] = []
    base = root / test_dir
    if not base.exists():
        return results
    for path in sorted(base.rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        module_reqs: list[str] = []
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets
            ):
                module_reqs.extend(_mark_reqs(stmt.value))

        def walk(body: list[ast.stmt], prefix: str, inherited: list[str], rel: str = rel) -> None:
            for stmt in body:
                if isinstance(stmt, ast.ClassDef) and stmt.name.startswith("Test"):
                    marks = [r for d in stmt.decorator_list for r in _mark_reqs(d)]
                    walk(stmt.body, f"{prefix}{stmt.name}::", inherited + marks)
                elif isinstance(
                    stmt, ast.FunctionDef | ast.AsyncFunctionDef
                ) and stmt.name.startswith("test"):
                    marks = [r for d in stmt.decorator_list for r in _mark_reqs(d)]
                    reqs = tuple(dict.fromkeys(inherited + marks))
                    results.append(MarkedTest(f"{rel}::{prefix}{stmt.name}", reqs))

        walk(tree.body, "", module_reqs)
    return results


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def load_harness_module(name: str) -> Any:
    """Import harness/<name>.py by path (avoids clashes such as stdlib `trace`)."""
    import importlib.util

    module_name = "harness_" + name.replace("/", "_")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, HARNESS_DIR / f"{name}.py")
    if spec is None or spec.loader is None:
        raise HarnessError(f"cannot load harness/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def emit_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))


def fail(message: str, code: int = EXIT_FAILED) -> int:
    print(message, file=sys.stderr)
    return code


def run_main(main: Any, argv: Sequence[str] | None = None) -> int:
    """Run `main(argv)` and map harness exceptions to exit codes."""
    try:
        return int(main(argv))
    except UsageError as exc:
        return fail(f"error: {exc}", EXIT_USAGE)
    except HarnessError as exc:
        return fail(f"failed: {exc}", EXIT_FAILED)
