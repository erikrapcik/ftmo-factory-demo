"""Self-tests for harness/schemas/feature_list.schema.json."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "harness/schemas/feature_list.schema.json").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

TODO: dict[str, Any] = {
    "id": "F001",
    "title": "Version command",
    "change": "0001-skeleton",
    "kind": "feature",
    "priority": 10,
    "depends_on": [],
    "reqs": ["REQ-CORE-001"],
    "description": "What to build, in plain words.",
    "verification": ["How a human would check it."],
    "acceptance_tests": ["tests/acceptance/core/test_version.py::test_plain_version"],
    "evals": [],
    "status": "todo",
    "blocked_by": None,
    "passes": False,
    "verified_at": None,
    "verified_commit": None,
    "added": "2026-11-27",
}


def _doc(*features: dict[str, Any]) -> dict[str, Any]:
    return {"schema_version": 2, "features": list(features)}


def _feature(**changes: Any) -> dict[str, Any]:
    feature = copy.deepcopy(TODO)
    feature.update(changes)
    return feature


DONE = _feature(
    status="done",
    passes=True,
    verified_at="2026-11-28T14:05:00+00:00",
    verified_commit="0123456789abcdef0123456789abcdef01234567",
)


def test_schema_is_valid_draft_2020_12() -> None:
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


def test_repository_feature_list_is_valid() -> None:
    document = json.loads((ROOT / "feature_list.json").read_text(encoding="utf-8"))
    VALIDATOR.validate(document)


@pytest.mark.parametrize(
    "feature",
    [
        pytest.param(TODO, id="todo"),
        pytest.param(DONE, id="done-with-evidence"),
        pytest.param(_feature(status="blocked", blocked_by="Q-001"), id="blocked"),
        pytest.param(_feature(status="idea", change=None, reqs=[], acceptance_tests=[]), id="idea"),
        pytest.param(_feature(status="dropped"), id="dropped"),
        pytest.param(_feature(status="retired", reqs=[], acceptance_tests=[]), id="retired"),
    ],
)
def test_valid_features(feature: dict[str, Any]) -> None:
    VALIDATOR.validate(_doc(feature))


@pytest.mark.parametrize(
    "feature",
    [
        pytest.param(_feature(status="done"), id="done-without-evidence"),
        pytest.param(_feature(passes=True), id="passes-without-done"),
        pytest.param(_feature(change=None), id="todo-without-change"),
        pytest.param(_feature(status="blocked"), id="blocked-without-question"),
        pytest.param(_feature(blocked_by="Q-001"), id="todo-with-question"),
        pytest.param(_feature(reqs=[]), id="todo-without-reqs"),
        pytest.param(_feature(id="1"), id="bad-id"),
        pytest.param(_feature(kind="chore"), id="bad-kind"),
        pytest.param(_feature(reqs=["REQ-core-1"]), id="bad-req"),
        pytest.param(
            _feature(acceptance_tests=["tests/features/test_x.py::t"]), id="bad-test-path"
        ),
        pytest.param(_feature(extra=True), id="unknown-field"),
        pytest.param(
            {key: value for key, value in TODO.items() if key != "added"}, id="missing-field"
        ),
        pytest.param(_feature(status="idea", change=None, reqs=[], passes=True), id="idea-passing"),
        pytest.param(_feature(status="retired", change=None), id="retired-without-change"),
    ],
)
def test_invalid_features(feature: dict[str, Any]) -> None:
    with pytest.raises(jsonschema.ValidationError):
        VALIDATOR.validate(_doc(feature))


def test_wrong_schema_version_is_invalid() -> None:
    with pytest.raises(jsonschema.ValidationError):
        VALIDATOR.validate({"schema_version": 1, "features": []})
