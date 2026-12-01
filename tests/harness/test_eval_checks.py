"""0007: eval check types for structured model output (json_*, max_sentences, no_dashes)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "run_evals_under_test", ROOT / "evals/run_evals.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


RUNNER = _runner()
OUTPUT = json.dumps(
    {
        "intent": "commit",
        "commitments": [{"n": "A", "at": "14:00"}, {"n": "C", "at": None}],
        "done": [],
        "nested": {"items": [{"k": 1}]},
    }
)


def grade(check: dict[str, Any], output: str = OUTPUT) -> bool:
    ok, detail = RUNNER.grade(check, output)
    assert detail
    return ok


def test_json_eq() -> None:
    assert grade({"type": "json_eq", "path": "intent", "value": "commit"})
    assert not grade({"type": "json_eq", "path": "intent", "value": "skip"})
    assert grade({"type": "json_eq", "path": "nested.items.0.k", "value": 1})
    assert grade({"type": "json_eq", "path": "commitments.1.at", "value": None})
    assert not grade({"type": "json_eq", "path": "missing", "value": None})


def test_json_list_has() -> None:
    assert grade(
        {"type": "json_list_has", "path": "commitments", "match": {"n": "A", "at": "14:00"}}
    )
    assert grade({"type": "json_list_has", "path": "commitments", "match": {"n": "C"}})
    assert not grade(
        {"type": "json_list_has", "path": "commitments", "match": {"n": "A", "at": "15:00"}}
    )
    assert not grade({"type": "json_list_has", "path": "done", "match": {"n": "C"}})
    assert not grade({"type": "json_list_has", "path": "intent", "match": {"n": "C"}})


def test_json_list_len() -> None:
    assert grade({"type": "json_list_len", "path": "commitments", "min": 2, "max": 2})
    assert not grade({"type": "json_list_len", "path": "commitments", "max": 1})
    assert grade({"type": "json_list_len", "path": "done", "max": 0})
    assert not grade({"type": "json_list_len", "path": "done", "min": 1})


@pytest.mark.parametrize("check_type", ["json_eq", "json_list_has", "json_list_len"])
def test_json_checks_fail_cleanly_on_non_json(check_type: str) -> None:
    check = {"type": check_type, "path": "a", "value": 1, "match": {"a": 1}, "min": 0}
    ok, detail = RUNNER.grade(check, "not json at all")
    assert not ok
    assert "not JSON" in detail


def test_max_sentences() -> None:
    assert grade({"type": "max_sentences", "value": 2}, "First one. Second one!")
    assert not grade({"type": "max_sentences", "value": 2}, "One. Two? Three.")
    assert grade({"type": "max_sentences", "value": 1}, "Version 1.2 is out")


def test_no_dashes() -> None:
    assert grade({"type": "no_dashes"}, "plain - hyphen is fine")
    assert not grade({"type": "no_dashes"}, "long \u2014 dash")
    assert not grade({"type": "no_dashes"}, "range 1\u20132")


def _schema() -> dict[str, Any]:
    return json.loads(
        (ROOT / "harness/schemas/eval_scenario.schema.json").read_text(encoding="utf-8")
    )


def _scenario(*checks: dict[str, Any]) -> dict[str, Any]:
    return {"id": "x", "area": "PLAN", "prompt": "p", "input": {}, "checks": list(checks)}


def test_schema_accepts_new_check_types() -> None:
    jsonschema.validate(
        _scenario(
            {"type": "json_eq", "path": "intent", "value": "commit"},
            {"type": "json_list_has", "path": "commitments", "match": {"n": "A"}},
            {"type": "json_list_len", "path": "commitments", "max": 1},
            {"type": "max_sentences", "value": 3},
            {"type": "no_dashes"},
        ),
        _schema(),
    )


@pytest.mark.parametrize(
    "check",
    [
        {"type": "json_eq", "value": "commit"},
        {"type": "json_list_has", "path": "commitments"},
        {"type": "json_list_len", "path": "commitments"},
        {"type": "max_sentences"},
        {"type": "word_preservation"},
    ],
)
def test_schema_rejects_incomplete_checks(check: dict[str, Any]) -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(_scenario(check), _schema())
