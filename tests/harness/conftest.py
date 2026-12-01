"""Fixtures for harness self-tests.

Script tests never touch the real repository state: `toy_repo` builds a small git repository
in tmp_path with a toy product, one spec, one acceptance test, one change and one feature,
and `run_script` runs the real harness scripts against it as subprocesses.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from envtools import clean_env

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
sys.path.append(str(HARNESS))  # appended so stdlib modules (e.g. trace) win

PY = sys.executable

PYPROJECT = f"""\
[project]
name = "toy"
version = "0.0.0"
requires-python = ">=3.12"
dependencies = []

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
addopts = ["--strict-markers", "-p", "no:cacheprovider"]

[tool.harness]
package = "toy"
src_dir = "src/toy"
python = {json.dumps(PY)}
pytest_cmd = [{json.dumps(PY)}, "-m", "pytest"]
check_all_cmd = [{json.dumps(PY)}, "-c", "pass"]

[tool.harness.loop]
initializer_change = "0001-toy"

[tool.harness.verify]
step_timeout_s = 120
architecture_tests = "tests/architecture"
static = [{{ name = "noop", cmd = [{json.dumps(PY)}, "-c", "pass"] }}]
"""

SPEC_CORE = """\
---
area: CORE
title: Core
status: active
last_change: 0001-toy
---

# Core

## Test-facing interface
- `toy.answer`

### REQ-CORE-001: Answer
The toy SHALL answer 42.

#### Scenario: plain answer
- GIVEN the toy package
- WHEN answer is called
- THEN it returns 42
"""

ACCEPTANCE = """\
import pytest

from toy import answer


@pytest.mark.req("REQ-CORE-001")
def test_plain_answer():
    assert answer() == 42
"""

FEATURE_TEST = """\
from toy import answer


def test_answer_is_int():
    assert isinstance(answer(), int)
"""

PROPOSAL = """\
---
id: 0001-toy
title: toy
class: minor
status: approved
created: 2026-11-27
gate1_approved_at: null
gate2_approved_at: 2026-11-27T10:00:00+00:00
implemented_at: null
ideas: []
adrs: []
areas: [CORE]
---

# 0001. toy

## Why

A toy needs an answer.

## Outcome

The toy answers 42.

## Scope

One function.

## Out of scope

Everything else.

## Behavior examples

answer() returns 42.

## Spec impact

| REQ | Impact | Summary |
|---|---|---|
| REQ-CORE-001 | ADDED | the answer |

## Invariants and risks touched

None.

## Alternatives considered

None.

## Size estimate

One feature.

## Open questions

None.
"""


def feature(fid: str = "F001", **changes: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": fid,
        "title": "Answer",
        "change": "0001-toy",
        "kind": "feature",
        "priority": 10,
        "depends_on": [],
        "reqs": ["REQ-CORE-001"],
        "description": "Return the answer.",
        "verification": ["answer() is 42"],
        "acceptance_tests": ["tests/acceptance/core/test_answer.py::test_plain_answer"],
        "evals": [],
        "status": "todo",
        "blocked_by": None,
        "passes": False,
        "verified_at": None,
        "verified_commit": None,
        "added": "2026-11-27",
    }
    entry.update(changes)
    return entry


@dataclass
class ToyRepo:
    path: Path

    def write(self, rel: str, text: str) -> Path:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def read(self, rel: str) -> str:
        return (self.path / rel).read_text(encoding="utf-8")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=clean_env(),
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def commit(self, message: str = "change") -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def features(self) -> dict[str, Any]:
        return json.loads(self.read("feature_list.json"))

    def set_features(self, *entries: dict[str, Any]) -> None:
        self.write(
            "feature_list.json",
            json.dumps({"schema_version": 2, "features": list(entries)}, indent=2) + "\n",
        )

    def feature(self, fid: str) -> dict[str, Any]:
        return next(f for f in self.features()["features"] if f["id"] == fid)

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def set_approval(self, change_id: str, **fields: Any) -> None:
        path = self.path / "harness/approvals.json"
        data = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.exists()
            else {"version": 1, "changes": {}}
        )
        record = data["changes"].setdefault(
            change_id, {"gate1": None, "gate2": None, "final": None}
        )
        record.update(fields)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def lock(self) -> None:
        result = run_script(self.path, "integrity.py", "lock", role="owner")
        assert result.returncode == 0, result.stdout + result.stderr


def run_script(
    cwd: Path, script: str, *args: str, role: str | None = None, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    # The suite may run inside Claude Code or a CI job; scripts must see a clean environment.
    full_env = clean_env(**(env or {}))
    if role:
        full_env["HARNESS_ROLE"] = role
    return subprocess.run(
        [PY, str(HARNESS / script), *args],
        cwd=cwd,
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def build_toy_repo(path: Path, *, with_feature_test: bool = True) -> ToyRepo:
    repo = ToyRepo(path)
    path.mkdir(parents=True, exist_ok=True)
    repo.git("init", "-q", "-b", "main")
    repo.git("config", "user.email", "toy@example.invalid")
    repo.git("config", "user.name", "Toy")
    repo.git("config", "commit.gpgsign", "false")
    repo.write("pyproject.toml", PYPROJECT)
    repo.write(".gitignore", "harness/logs/\nharness/state/\n__pycache__/\n")
    shutil.copy(ROOT / "tests/conftest.py", repo.write("tests/conftest.py", ""))
    questions = (ROOT / "harness/questions.md").read_text(encoding="utf-8")
    marker = "<!-- Entries start below this line. -->"
    # Only the header: the repository's own questions must not leak into toy repositories (0008).
    repo.write("harness/questions.md", questions.split(marker)[0] + marker + "\n")
    for rel in (
        "INVARIANTS.md",
        "progress.md",
        "specs/_retired.md",
        "specs/README.md",
    ):
        shutil.copy(ROOT / rel, repo.write(rel, ""))
    shutil.copytree(ROOT / "changes/_templates", path / "changes/_templates")
    shutil.copytree(ROOT / "docs/adr", path / "docs/adr")
    repo.write("src/toy/__init__.py", "def answer() -> int:\n    return 42\n")
    repo.write("specs/core.md", SPEC_CORE.split("### REQ-CORE-001")[0])
    repo.set_features()
    repo.write("harness/approvals.json", json.dumps({"version": 1, "changes": {}}, indent=2) + "\n")
    repo.lock()
    repo.commit("base")
    repo.git("switch", "-q", "-c", "change/0001-toy")
    repo.write("changes/0001-toy/proposal.md", PROPOSAL)
    repo.write("changes/0001-toy/review.md", "# review\n")
    repo.write("specs/core.md", SPEC_CORE)
    repo.write("tests/acceptance/core/test_answer.py", ACCEPTANCE)
    repo.set_features(feature())
    repo.write(
        "harness/approvals.json",
        json.dumps(
            {
                "version": 1,
                "changes": {
                    "0001-toy": {"gate1": None, "gate2": "2026-11-27T10:00:00+00:00", "final": None}
                },
            },
            indent=2,
        )
        + "\n",
    )
    repo.lock()
    repo.commit("0001: plan toy")
    if with_feature_test:
        repo.write("tests/features/test_F001_answer.py", FEATURE_TEST)
        repo.commit("F001: Answer")
    return repo


@pytest.fixture
def toy(tmp_path: Path) -> ToyRepo:
    return build_toy_repo(tmp_path / "toy")


@pytest.fixture
def toy_factory(tmp_path: Path) -> Iterator[Callable[..., ToyRepo]]:
    counter = iter(range(1000))

    def make(**kwargs: Any) -> ToyRepo:
        return build_toy_repo(tmp_path / f"toy{next(counter)}", **kwargs)

    yield make


def _real_logs() -> dict[str, tuple[int, int]]:
    logs = ROOT / "harness/logs"
    return (
        {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(logs.glob("*.jsonl"))}
        if logs.exists()
        else {}
    )


@pytest.fixture(scope="session", autouse=True)
def _real_logs_untouched() -> Iterator[None]:
    """F008 (change 0004): the self-tests never write into the real repository's logs."""
    before = _real_logs()
    yield
    after = _real_logs()
    assert after == before, (
        "the test suite changed the real harness/logs (or a loop or session wrote to them while the "
        f"suite ran; one owner and one loop at a time): {sorted(set(after.items()) ^ set(before.items()))}"
    )
