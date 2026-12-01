"""Change 0001: harness code may read only environment variables that clean_env() removes."""

from __future__ import annotations

import ast
from pathlib import Path

from envtools import EMPTY_DENYLIST, clean_env, is_stripped

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [
    *(ROOT / "harness").rglob("*.py"),
    *(ROOT / ".claude/hooks").glob("*.py"),
    *(ROOT / "evals").rglob("*.py"),
]
SHELL_SOURCES = [
    ROOT / "harness/bin/hook",
    *sorted((ROOT / "harness/git-hooks").iterdir()),
    ROOT / "init.sh",
]
READ_METHODS = {"get", "pop", "setdefault"}
# Reads with a computed name, each reviewed: (file, function) -> why it is safe.
DYNAMIC_READS = {
    ("harness/agent_session.py", "inside_claude_code"): "loops over CLAUDE_SESSION_MARKERS",
    ("harness/agent_session.py", "run"): "HARNESS_MODEL_<ROLE>, covered by the HARNESS_ prefix",
    ("harness/run_agent_loop.py", "pick"): "the limit names passed by load_limits",
}
SHELL_ALLOWED = {"HOME", "PATH", "TMPDIR"}
ENV_OBJECTS = {"environ", "env", "source"}
# Names read indirectly (through a variable or a helper); the scan must find them too.
KNOWN = {
    "HARNESS_ROLE",
    "HARNESS_ROOT",
    "HARNESS_CLAUDE_BIN",
    "HARNESS_PRIVATE_DENYLIST",
    "GITHUB_HEAD_REF",
    "GITHUB_REF",
    "CLAUDE_PROJECT_DIR",
    "MAX_SESSIONS",
    "MAX_COST_USD",
    "CLAUDECODE",
    "CLAUDE_CODE_CHILD_SESSION",
}


def _is_env(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr in ENV_OBJECTS
    return isinstance(node, ast.Name) and node.id in ENV_OBJECTS


def _functions(tree: ast.AST) -> dict[int, str]:
    owner: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for child in ast.walk(node):
                owner[id(child)] = node.name  # walk visits outer first, so the innermost wins
    return owner


def scan() -> tuple[set[str], set[tuple[str, str]]]:
    """(literal names read, (file, function) of reads with a computed name)."""
    names: set[str] = set()
    dynamic: set[tuple[str, str]] = set()
    for path in SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = _functions(tree)
        rel = path.relative_to(ROOT).as_posix()

        def record(
            key: ast.AST, node: ast.AST, rel: str = rel, owner: dict[int, str] = owner
        ) -> None:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                names.add(key.value)
            elif (
                isinstance(key, ast.JoinedStr)
                and key.values
                and isinstance(key.values[0], ast.Constant)
            ):
                names.add(str(key.values[0].value) + "*")
                dynamic.add((rel, owner.get(id(node), "<module>")))
            else:
                dynamic.add((rel, owner.get(id(node), "<module>")))

        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and _is_env(node.value):
                record(node.slice, node)
            elif isinstance(node, ast.Call) and node.args:
                func = node.func
                if isinstance(func, ast.Attribute) and (
                    (func.attr in READ_METHODS and _is_env(func.value)) or func.attr == "getenv"
                ):
                    record(node.args[0], node)
                if isinstance(func, ast.Name) and func.id == "pick" and len(node.args) > 1:
                    record(node.args[1], node)
            elif isinstance(node, ast.Compare) and any(_is_env(c) for c in node.comparators):
                record(node.left, node)
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id.endswith("MARKERS") for t in node.targets)
                and isinstance(node.value, ast.Tuple)
            ):
                names.update(str(e.value) for e in node.value.elts if isinstance(e, ast.Constant))
    return {n for n in names if n.isupper() or n.endswith("*")}, dynamic


def env_names() -> set[str]:
    return scan()[0]


def shell_names() -> set[str]:
    import re

    names: set[str] = set()
    for path in SHELL_SOURCES:
        text = path.read_text(encoding="utf-8")
        assigned = set(re.findall(r"(?m)^\s*([A-Z_][A-Z0-9_]*)=", text))
        used = set(re.findall(r"\$\{?([A-Z_][A-Z0-9_]*)", text))
        names |= used - assigned
    return names


def test_scan_finds_the_known_variables() -> None:
    assert env_names() >= KNOWN


def test_every_variable_the_harness_reads_is_cleaned() -> None:
    allowed_through = {"TMPDIR"}  # only selects a temp directory; never changes a decision
    leaking = sorted(
        n for n in env_names() if n not in allowed_through and not is_stripped(n.rstrip("*"))
    )
    assert not leaking, f"clean_env() must remove these variables: {leaking}"


def test_clean_env_overrides_and_private_denylist(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GITHUB_HEAD_REF", "harness/bootstrap")
    monkeypatch.setenv("MAX_SESSIONS", "0")
    monkeypatch.setenv("HARNESS_PRIVATE_DENYLIST", "/somewhere/private.txt")
    env = clean_env(HARNESS_ROLE="coding")
    assert "GITHUB_HEAD_REF" not in env and "MAX_SESSIONS" not in env
    assert env["HARNESS_PRIVATE_DENYLIST"] == EMPTY_DENYLIST and env["HARNESS_ROLE"] == "coding"


def test_ci_pull_request_variables_do_not_change_test_results(toy, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from conftest import run_script

    monkeypatch.setenv("GITHUB_HEAD_REF", "harness/bootstrap")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/1/merge")
    result = run_script(toy.path, "checks/pr_gate.py")
    assert "pr gate (change/0001-toy)" in result.stdout


def test_dynamic_environment_reads_are_reviewed() -> None:
    _, dynamic = scan()
    unreviewed = sorted(dynamic - set(DYNAMIC_READS))
    assert not unreviewed, (
        f"review these computed environment reads and list them in DYNAMIC_READS: {unreviewed}"
    )
    stale = sorted(set(DYNAMIC_READS) - dynamic)
    assert not stale, f"DYNAMIC_READS lists reads that no longer exist: {stale}"


def test_shell_scripts_read_only_cleaned_variables() -> None:
    leaking = sorted(n for n in shell_names() if n not in SHELL_ALLOWED and not is_stripped(n))
    assert not leaking, f"shell scripts read variables clean_env() keeps: {leaking}"
    assert {"CLAUDE_PROJECT_DIR", "HARNESS_ROLE"} <= shell_names()
