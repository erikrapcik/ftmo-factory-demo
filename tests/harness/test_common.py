"""Unit tests for harness/common.py: globs, permission decisions, front matter, spec parser."""

from __future__ import annotations

import pytest

import common


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("src/a.py", "src/**", True),
        ("src/x/y/z.py", "src/**", True),
        ("srcx/a.py", "src/**", False),
        ("tests/features/test_F001_a.py", "tests/features/test_F001_*.py", True),
        ("tests/features/sub/test_F001_a.py", "tests/features/test_F001_*.py", False),
        ("changes/0001-x/review.md", "changes/*/review.md", True),
        (".claude/settings.local.json", ".claude/**", True),
        ("a/b.md", "**/b.md", True),
        ("b.md", "**/b.md", True),
    ],
)
def test_glob_match(path: str, pattern: str, expected: bool) -> None:
    assert common.glob_match(path, pattern) is expected


@pytest.mark.parametrize(
    ("role", "path", "branch", "frozen", "exists", "allowed"),
    [
        ("coding", "src/pkg/domain/x.py", "change/0001-a", False, True, True),
        ("coding", "tests/acceptance/core/test_a.py", "change/0001-a", False, True, False),
        ("coding", "tests/features/test_F001_a.py", "change/0001-a", False, True, True),
        ("coding", "tests/features/test_F001_a.py", "change/0001-a", True, True, False),
        ("coding", "feature_list.json", "change/0001-a", False, True, False),
        ("coding", "progress.md", "change/0001-a", False, True, True),
        ("coding", "harness/questions.md", "change/0001-a", False, True, True),
        ("coding", "harness/common.py", "change/0001-a", False, True, False),
        ("coding", ".claude/settings.local.json", "change/0001-a", False, False, False),
        ("planner", "specs/core.md", "change/0001-a", False, True, True),
        ("planner", "specs/core.md", "main", False, True, False),
        ("planner", "src/pkg/app/cli.py", "change/0001-a", False, True, False),
        ("planner", "docs/adr/0009-new.md", "change/0001-a", False, False, True),
        (
            "planner",
            "docs/adr/0001-record-architecture-decisions.md",
            "change/0001-a",
            False,
            True,
            False,
        ),
        ("reviewer", "changes/0001-a/review.md", "change/0001-a", False, True, True),
        ("reviewer", "changes/0001-a/proposal.md", "change/0001-a", False, True, False),
        ("reviewer", "src/a.py", "change/0001-a", False, True, False),
        (None, "src/a.py", "main", False, True, True),
        (None, "INVARIANTS.md", "main", False, True, False),
        ("owner", "INVARIANTS.md", "main", False, True, True),
        ("coding", "tests/harness/test_x.py", "change/0001-a", False, True, False),
        ("coding", "docs/harness.md", "change/0001-a", False, True, False),
        ("planner", "config/copy/sk.toml", "change/0001-a", False, True, True),
        ("planner", "config/copy/sk.toml", "main", False, True, False),
        ("coding", "config/copy/sk.toml", "change/0001-a", False, True, False),
        ("initializer", "config/schedule.toml", "change/0001-a", False, False, False),
        ("reviewer", "config/tone/strict.toml", "change/0001-a", False, True, False),
        ("coding", "deploy/pkg.service", "change/0001-a", False, False, True),
        ("initializer", "deploy/pkg.env.example", "change/0001-a", False, False, True),
        ("planner", "deploy/pkg.service", "change/0001-a", False, True, False),
        ("reviewer", "deploy/pkg.service", "change/0001-a", False, True, False),
    ],
)
def test_decide(
    role: str | None, path: str, branch: str, frozen: bool, exists: bool, allowed: bool
) -> None:
    decision = common.decide(role, path, branch=branch, frozen=frozen, exists=exists)
    assert decision.allowed is allowed, decision.reason


def test_denial_names_invariant_and_alternative() -> None:
    decision = common.decide("coding", "tests/acceptance/x/test_a.py", branch="change/0001-a")
    assert "INV-001" in decision.reason
    assert "harness/questions.md" in decision.reason


def test_every_rule_defines_every_role() -> None:
    for rule in common.PERMISSION_MATRIX:
        assert set(rule.perms) == set(common.ROLES), rule.label


def test_front_matter_round_trip() -> None:
    text = (
        "---\nid: 0001-a\ncount: 3\nflag: true\nnone: null\nitems: [A, B]\nempty: []\n---\nbody\n"
    )
    data, body = common.parse_front_matter(text)
    assert data == {
        "id": "0001-a",
        "count": 3,
        "flag": True,
        "none": None,
        "items": ["A", "B"],
        "empty": [],
    }
    assert body == "body\n"
    assert common.parse_front_matter(common.render_front_matter(data, body)) == (data, body)


def test_front_matter_list_items_stay_strings() -> None:
    data, _ = common.parse_front_matter("---\nadrs: [0001, 0010, '7']\n---\n")
    assert data["adrs"] == ["0001", "0010", "7"]


@pytest.mark.parametrize(
    "text",
    [
        "no front matter\n",
        "---\nKey: x\n---\n",
        "---\na: [x\n---\n",
        "---\na: 1\na: 2\n---\n",
        "---\na: 1\n",
    ],
)
def test_front_matter_errors(text: str) -> None:
    with pytest.raises(common.HarnessError):
        common.parse_front_matter(text)


SPEC = """---
area: CORE
title: Core
status: active
last_change: 0001-a
---

## Test-facing interface
- `pkg.api`

### REQ-CORE-001: One
The system SHALL do one thing.

Details paragraph.

#### Scenario: first
- GIVEN a
- AND b
- WHEN c
- THEN d
"""


def test_spec_parser_reads_requirement() -> None:
    spec = common.parse_spec(SPEC, "specs/core.md")
    assert spec.errors == []
    assert spec.interface == ["pkg.api"]
    (req,) = spec.requirements
    assert (req.id, req.title, req.statement, req.details) == (
        "REQ-CORE-001",
        "One",
        "The system SHALL do one thing.",
        "Details paragraph.",
    )
    assert req.scenarios[0].steps[1] == ("AND", "b")


@pytest.mark.parametrize(
    ("replace", "by", "message"),
    [
        ("SHALL do", "does", "SHALL exactly once"),
        ("SHALL do", "SHOULD SHALL do", "SHOULD"),
        ("- WHEN c\n- THEN d", "- THEN d\n- WHEN c", "after a later step"),
        ("- THEN d\n", "", "missing THEN"),
        ("area: CORE", "area: core", "uppercase"),
        ("### REQ-CORE-001: One", "### REQ-CORE-1: One", "malformed requirement heading"),
    ],
)
def test_spec_parser_errors(replace: str, by: str, message: str) -> None:
    spec = common.parse_spec(SPEC.replace(replace, by), "specs/core.md")
    assert any(message in error for error in spec.errors), spec.errors


def test_canonical_feature_list_ignores_volatile_fields_and_ideas() -> None:
    base = {
        "schema_version": 2,
        "features": [{"id": "F001", "title": "a", "status": "todo", "passes": False}],
    }
    done = {
        "schema_version": 2,
        "features": [
            {"id": "F001", "title": "a", "status": "done", "passes": True},
            {"id": "F002", "title": "idea", "status": "idea", "passes": False},
        ],
    }
    renamed = {
        "schema_version": 2,
        "features": [{"id": "F001", "title": "b", "status": "todo", "passes": False}],
    }
    assert common.canonical_feature_list(base) == common.canonical_feature_list(done)
    assert common.canonical_feature_list(base) != common.canonical_feature_list(renamed)


def test_questions_parser(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness/questions.md").write_text(
        "# Questions\n\n```\n## Q-NNN: example\n```\n<!-- Entries start below this line. -->\n\n"
        "## Q-001: What?\n- Status: open\n- Asked: 2026-11-27 by coding, feature F002, change 0001-a\n\n"
        "## Q-002: Done?\n- Status: answered\n- Asked: 2026-11-27 by planner, feature -, change -\n",
        encoding="utf-8",
    )
    questions = common.load_questions(tmp_path)
    assert [(q.id, q.status, q.features) for q in questions] == [
        ("Q-001", "open", ("F002",)),
        ("Q-002", "answered", ()),
    ]
    assert common.next_question_id(tmp_path) == "Q-003"


def test_config_is_locked_and_deploy_is_not() -> None:
    """0007: config/ is owner-approved behavior (frozen at gate 2), deploy/ is product work."""
    assert common.is_protected("config/copy/sk.toml")
    assert common.is_protected("config/tone/weekend.toml")
    assert not common.is_protected("deploy/pkg.service")
