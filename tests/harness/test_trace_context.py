"""H17 (trace), H19 (context pack) and H25 (file-layout independence)."""

from __future__ import annotations

import json

from conftest import SPEC_CORE, ToyRepo, feature, run_script


def trace(repo: ToyRepo, *args: str) -> tuple[int, dict]:  # type: ignore[type-arg]
    result = run_script(repo.path, "trace.py", "--json", *args)
    return result.returncode, json.loads(result.stdout)


def test_h17_clean_fixture_has_no_gaps(toy: ToyRepo) -> None:
    code, data = trace(toy, "--strict")
    assert code == 0 and data["gaps"] == []
    assert data["rows"][0]["tests"] == ["tests/acceptance/core/test_answer.py::test_plain_answer"]
    assert data["rows"][0]["features"] == ["F001"]


def test_h17_reports_gaps_and_strict_fails(toy: ToyRepo) -> None:
    toy.write(
        "specs/core.md",
        SPEC_CORE
        + "\n### REQ-CORE-002: Lonely\nThe toy SHALL be lonely.\n\n#### Scenario: s\n- GIVEN a\n- WHEN b\n- THEN c\n",
    )
    toy.write(
        "tests/acceptance/core/test_ghost.py",
        'import pytest\n\n@pytest.mark.req("REQ-CORE-777")\ndef test_ghost():\n    pass\n',
    )
    toy.set_features(feature(), feature("F002", reqs=[]), feature("F003", reqs=["REQ-CORE-404"]))
    code, data = trace(toy)
    assert code == 0
    gaps = "\n".join(data["gaps"])
    assert "REQ-CORE-002 has no acceptance test" in gaps
    assert "references unknown requirement REQ-CORE-777" in gaps
    assert "F002 has no requirements" in gaps
    assert "F003 references unknown requirement REQ-CORE-404" in gaps
    assert trace(toy, "--strict")[0] == 1


def test_h17_done_feature_must_cover_its_requirements(toy: ToyRepo) -> None:
    toy.set_features(
        feature(
            status="done",
            passes=True,
            verified_at="2026-11-28T10:00:00+00:00",
            verified_commit="a" * 40,
            acceptance_tests=[],
        )
    )
    _, data = trace(toy)
    assert "REQ-CORE-001 of done feature F001 is not covered" in "\n".join(data["gaps"])


def test_h19_context_pack_contains_requirement_text_and_scenarios(toy: ToyRepo) -> None:
    result = run_script(toy.path, "context.py", "F001")
    assert result.returncode == 0, result.stderr
    text = result.stdout
    for expected in (
        "# Context pack: F001 Answer",
        "### REQ-CORE-001: Answer",
        "The toy SHALL answer 42.",
        "#### Scenario: plain answer",
        "- THEN it returns 42",
        "CORE: toy.answer",
        "tests/acceptance/core/test_answer.py::test_plain_answer",
        "INV-001",
        "tests/features/test_F001_<topic>.py",
    ):
        assert expected in text, expected
    assert run_script(toy.path, "context.py", "F404").returncode == 2


def test_h25_moving_a_requirement_changes_nothing(toy: ToyRepo) -> None:
    before_trace = trace(toy)[1]
    before_pack = json.loads(run_script(toy.path, "context.py", "F001", "--json").stdout)
    before_validate = json.loads(
        run_script(toy.path, "change.py", "validate", "0001", "--json").stdout
    )
    head, block = SPEC_CORE.split("### REQ-CORE-001")
    toy.write("specs/core.md", head)
    toy.write(
        "specs/core-answers.md",
        "---\narea: CORE\ntitle: Core answers\nstatus: active\nlast_change: 0001-toy\n---\n\n"
        "### REQ-CORE-001" + block,
    )
    after_trace = trace(toy)[1]
    after_pack = json.loads(run_script(toy.path, "context.py", "F001", "--json").stdout)
    after_validate = json.loads(
        run_script(toy.path, "change.py", "validate", "0001", "--json").stdout
    )
    for row in before_trace["rows"] + after_trace["rows"]:
        row.pop("file")
    assert after_trace == before_trace
    assert after_pack == before_pack
    assert after_validate == before_validate
