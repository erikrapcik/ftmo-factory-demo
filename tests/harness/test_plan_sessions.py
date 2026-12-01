"""Harness 1.4.0: plan.py marks unfinished sessions, continues them, and never suggests a
gate after a failure or an unfinished detail session."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_loop_and_plan import Fake, sessions

from conftest import ToyRepo, run_script


def plan_new(toy: ToyRepo, fake: Fake, cls: str) -> Any:
    toy.git("switch", "-q", "main")
    return run_script(
        toy.path,
        "plan.py",
        "Add a greeting",
        "--class",
        cls,
        "--slug",
        "greet",
        env=fake.env,
        role="owner",
    )


def plan_change(toy: ToyRepo, fake: Fake, *args: str) -> Any:
    return run_script(
        toy.path, "plan.py", "notes", "--change", "0002", *args, env=fake.env, role="owner"
    )


def planner_records(toy: ToyRepo) -> list[dict[str, Any]]:
    return [r for r in sessions(toy) if r["role"] == "planner"]


def test_finished_draft_session_suggests_gate_1(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = plan_new(toy, fake, "major")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "planner session ended (ok)" in result.stdout
    assert "approve 0002 --gate 1" in result.stdout
    assert planner_records(toy)[-1]["unfinished"] is False


def test_turn_limit_marks_the_session_unfinished_without_gate_hint(
    toy: ToyRepo, tmp_path: Path
) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "max_turns"}])
    result = plan_new(toy, fake, "major")
    assert result.returncode == 1
    assert "UNFINISHED: turn limit reached" in result.stdout
    assert "--gate" not in result.stdout
    assert "--change 0002 --continue --max-turns" in result.stdout
    record = planner_records(toy)[-1]
    assert record["unfinished"] is True and record["unfinished_reason"] == "turn limit reached"


def test_failed_session_gives_no_gate_hint(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "error"}])
    result = plan_new(toy, fake, "major")
    assert result.returncode == 1
    assert "UNFINISHED: session failed" in result.stdout
    assert "--gate" not in result.stdout and "change.py approve" not in result.stdout


def test_unfinished_detail_session_gives_no_gate_2_hint(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = plan_new(toy, fake, "minor")
    assert result.returncode == 1
    assert "not ready-for-gate-2" in result.stdout
    assert "--gate 2" not in result.stdout


def test_continue_picks_up_the_dirty_tree_of_an_unfinished_session(
    toy: ToyRepo, tmp_path: Path
) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "max_turns", "dirty": True}, {"kind": "noop"}])
    first = plan_new(toy, fake, "major")
    assert first.returncode == 1
    assert toy.git("status", "--porcelain").strip()
    plain = plan_change(toy, fake)
    assert plain.returncode == 2
    assert "add --continue" in plain.stderr
    again = plan_change(toy, fake, "--continue", "--max-turns", "120")
    assert again.returncode == 0, again.stdout + again.stderr
    prompt = fake.calls()[-1]["prompt"]
    assert "ended unfinished (turn limit reached)" in prompt
    assert fake.calls()[-1]["argv"][fake.calls()[-1]["argv"].index("--max-turns") + 1] == "120"
    assert planner_records(toy)[-1]["unfinished"] is False


def test_continue_refuses_when_nothing_is_unfinished(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    assert plan_new(toy, fake, "major").returncode == 0
    result = plan_change(toy, fake, "--continue")
    assert result.returncode == 2
    assert "did not end unfinished" in result.stderr


def test_continue_needs_a_change(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    result = run_script(toy.path, "plan.py", "x", "--continue", env=fake.env, role="owner")
    assert result.returncode == 2 and "--continue needs --change" in result.stderr


def test_dirty_tree_of_another_kind_is_still_refused(toy: ToyRepo, tmp_path: Path) -> None:
    fake = Fake(tmp_path / "fake", [{"kind": "max_turns", "dirty": True}])
    assert plan_new(toy, fake, "major").returncode == 1
    toy.write("src/toy/stray.py", "X = 1\n")
    result = plan_change(toy, fake, "--continue")
    assert result.returncode == 2 and "not clean" in result.stderr
    assert json.loads(json.dumps(planner_records(toy)[-1]))["unfinished"] is True
