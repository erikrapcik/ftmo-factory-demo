"""One clean environment for every process the harness self-tests start (change 0001, INV-012).

The harness reads configuration from environment variables (roles, limits, claude binary,
models, CI branch refs, Claude Code session markers, the private denylist). A test must never
see the values of the machine or CI job it runs on, so every subprocess gets `clean_env()`.
tests/harness/test_environment_isolation.py fails when harness code reads a variable this
module does not remove.
"""

from __future__ import annotations

import os

STRIPPED_PREFIXES = ("HARNESS_", "GITHUB_", "FAKE_CLAUDE_")
STRIPPED_NAMES = frozenset(
    {
        "CLAUDECODE",
        "CLAUDE_CODE_CHILD_SESSION",
        "CLAUDE_PROJECT_DIR",
        "MAX_SESSIONS",
        "MAX_TURNS",
        "STALL_LIMIT",
        "MAX_ATTEMPTS",
        "MAX_COST_USD",
    }
)
# The owner's private denylist must never influence tests: point at an empty file.
EMPTY_DENYLIST = os.devnull


def is_stripped(name: str) -> bool:
    return name in STRIPPED_NAMES or name.startswith(STRIPPED_PREFIXES)


def clean_env(**overrides: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not is_stripped(key)}
    env["HARNESS_PRIVATE_DENYLIST"] = EMPTY_DENYLIST
    env["HARNESS_NOTIFY"] = "0"  # no desktop notifications from tests (change 0008)
    env["HARNESS_AUTO_START"] = "0"  # no Terminal windows from tests (harness 2.1.0)
    env.update(overrides)
    return env
