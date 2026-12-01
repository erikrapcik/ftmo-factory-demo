"""Change 0003: every command a role prompt names is allowed in that role's unattended session.

Unattended sessions run with --permission-mode dontAsk and the allowlist in
agent_session.SHELL_COMMANDS. The matcher below follows the documented rule semantics: a `*`
matches any text, and a trailing ` *` also matches the bare command. It cannot run Claude
Code's own matcher; it keeps prompts and allowlist consistent.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import common

agent_session = common.load_harness_module("agent_session")
PROMPTS = Path(__file__).resolve().parents[2] / "harness/prompts"
ROLE_PROMPTS = {
    "initializer": ("coding.md", "initializer.md"),
    "coding": ("coding.md",),
    "planner": ("planner.md",),
}
COMMAND_START = re.compile(
    r"^(?:\./|\.venv/bin/|[A-Z_][A-Z0-9_]*=|"
    r"(?:uv|git|ls|cat|head|tail|grep|rg|find|wc|mkdir|make|npm|cd|python3?|pytest|ruff|pyright|sh|bash|"
    r"echo|rm|cp|mv|sed|touch|env|export|curl|wget|pip|claude)(?:\s|$))"
)
QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
SEPARATORS = re.compile(r"\s*(?:&&|\|\||\||;)\s*")


def rule_regex(rule: str) -> re.Pattern[str]:
    inner = rule[len("Bash(") : -1]
    if inner.endswith(" *") and inner.count("*") == 1:
        return re.compile("^" + re.escape(inner[:-2]) + r"(?: .*)?$", re.S)
    return re.compile("^" + ".*".join(re.escape(part) for part in inner.split("*")) + "$", re.S)


PACKAGE = "toypkg"  # any safe package name; the real one comes from [tool.harness]


def allowed(command: str, role: str) -> bool:
    return any(
        rule_regex(rule).match(command) for rule in agent_session.shell_commands(role, PACKAGE)
    )


def split_sections(text: str) -> tuple[str, str]:
    """(text outside the Shell commands section, the section itself)."""
    match = re.search(r"(?ms)^## Shell commands\n(.*?)(?=^## )", text)
    if not match:
        return text, ""
    return text[: match.start()] + text[match.end() :], match.group(1)


def candidates(text: str) -> list[str]:
    """Inline code spans and the lines of fenced code blocks."""
    spans = re.findall(r"`([^`\n]+)`", re.sub(r"(?ms)^```.*?^```", "", text))
    for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", text):
        spans.extend(line for line in block.splitlines() if line.strip())
    return spans


def commands_in(text: str) -> list[str]:
    commands: list[str] = []
    for span in candidates(text):
        span = re.sub(r"<[^>]+>", "X", span).strip().removeprefix("$ ")
        if not COMMAND_START.match(span):
            continue
        # quoted text (commit messages) never separates commands
        unquoted = QUOTED.sub("Q", span)
        commands.extend(part for part in SEPARATORS.split(unquoted) if part)
    return commands


def violations(role: str, texts: list[str]) -> list[str]:
    return [
        cmd
        for text in texts
        for cmd in commands_in(split_sections(text)[0])
        if not allowed(cmd, role)
    ]


@pytest.mark.parametrize("role", list(ROLE_PROMPTS))
def test_every_command_in_the_prompts_is_allowed(role: str) -> None:
    texts = [(PROMPTS / name).read_text(encoding="utf-8") for name in ROLE_PROMPTS[role]]
    assert commands_in(texts[0]), "the scan found no commands; the pattern is broken"
    assert violations(role, texts) == []


@pytest.mark.parametrize(("role", "prompt"), [("coding", "coding.md"), ("planner", "planner.md")])
def test_shell_commands_section_matches_the_allowlist(role: str, prompt: str) -> None:
    _, section = split_sections((PROMPTS / prompt).read_text(encoding="utf-8"))
    assert section, f"{prompt} has no '## Shell commands' section"

    def norm(form: str) -> str:
        return form.removesuffix(" *")

    listed = {
        norm(span)
        for span in re.findall(r"`([^`\n]+)`", section)
        if span != "*" and (span.endswith("*") or span == "./init.sh")
    }
    expected = {norm(rule[len("Bash(") : -1]) for rule in agent_session.SHELL_COMMANDS[role]}
    assert listed == expected


def test_initializer_and_coding_share_the_coding_prompt_list() -> None:
    # the initializer follows the Shell commands section of coding.md
    assert agent_session.SHELL_COMMANDS["initializer"] == agent_session.SHELL_COMMANDS["coding"]


def test_quoted_separators_do_not_split_commands() -> None:
    assert commands_in("`git commit -m 'a; b | c' --trailer \"X: y\"`") == [
        "git commit -m Q --trailer Q"
    ]


def test_fenced_blocks_and_more_command_words_are_scanned() -> None:
    prompt = "```\npytest -q\n```\nThen `.venv/bin/pytest x` and `FOO=1 uv run pytest` and `echo done`.\n"
    assert sorted(violations("coding", [prompt])) == sorted(
        ["pytest -q", ".venv/bin/pytest x", "FOO=1 uv run pytest", "echo done"]
    )


def test_initializer_prompt_points_to_the_shell_section() -> None:
    assert '"Shell commands"' in (PROMPTS / "initializer.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["initializer", "coding", "planner", "reviewer"])
def test_loop_passes_the_role_allowlist(role: str) -> None:
    command = agent_session.build_command("claude", role, "prompt", "sonnet", 5, "sid", PACKAGE)
    tools = command[command.index("--allowedTools") + 1 : command.index("--disallowedTools")]
    assert set(agent_session.shell_commands(role, PACKAGE)) <= set(tools)
    assert not any("<package>" in tool for tool in tools)
    assert ("Edit" in tools) is (role != "reviewer")


def test_session_80d131fd_commands_are_allowed_now() -> None:
    """The commands the first initializer session was denied (change 0002)."""
    for command in (
        "./init.sh 2>&1",
        "tail -20",
        ".venv/bin/python harness/doctor.py 2>&1",
        "./init.sh",
    ):
        assert allowed(command, "initializer"), command
    assert not allowed("cd /Users/x/repo", "initializer")


def test_checker_flags_commands_outside_the_allowlist() -> None:
    prompt = "Run `make test`, then `uv run pytest`, then `uv run python x.py`, then `npm install && git status`.\n"
    assert violations("coding", [prompt]) == ["make test", "uv run python x.py", "npm install"]


def test_agents_may_run_the_product_cli() -> None:
    """F012 (change 0004): verification steps may run the product command line."""
    assert allowed(f"uv run {PACKAGE} --version", "coding")
    assert allowed(f"uv run {PACKAGE}", "initializer")
    assert not allowed(f"uv run {PACKAGE} --version", "planner")
    assert not allowed("uv run python -c x", "coding")
    command = agent_session.build_command("claude", "coding", "p", "sonnet", 5, "sid", "otherpkg")
    assert "Bash(uv run otherpkg *)" in command


@pytest.mark.parametrize("package", ["", "python", "sh", "uv", "bad name", "pkg;rm"])
def test_unsafe_package_names_drop_the_product_cli_rule(package: str) -> None:
    rules = agent_session.shell_commands("coding", package)
    assert not any(
        rule.startswith("Bash(uv run ")
        and not rule.startswith(
            (
                "Bash(uv run pytest",
                "Bash(uv run ruff",
                "Bash(uv run pyright",
                "Bash(uv run lint-imports",
            )
        )
        for rule in rules
    )
    assert "Bash(./init.sh *)" in rules
