"""Change 0008: usage limits, waiting, resume of interrupted work, live progress, notifications."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import pytest
from test_loop_and_plan import Fake, loop_repo, run_loop, sessions

import common
from conftest import ROOT, ToyRepo, run_script

waiting = common.load_harness_module("waiting")
session_view = common.load_harness_module("session_view")
notify = common.load_harness_module("notify")

NOW = "2026-12-02T02:10:00"  # a Wednesday, local time


def local(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).astimezone()


# --- detection and reset time -----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "You've hit your session limit · resets 4:00am",
        "You've hit your weekly limit · resets Mon 12:00am",
        "You've hit your Opus limit · resets 3:45pm",
        "Claude AI usage limit reached|1796180400",
        "5-hour limit reached · resets 3pm\nYou've hit your limit",
    ],
)
def test_limit_messages_are_recognized(text: str) -> None:
    assert waiting.classify_limit(["", text], local(NOW)) is not None


@pytest.mark.parametrize(
    "text",
    [
        "API Error: Server is temporarily limiting requests (not your usage limit)",
        "Repeated 529 Overloaded errors",
        "error_max_turns",
        "the test hit a timeout limit of 5 s",
        "",
    ],
)
def test_other_failures_are_not_limits(text: str) -> None:
    assert waiting.classify_limit([text], local(NOW)) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("resets 4:00am", "2026-12-02T04:02:00"),
        ("resets 1am", "2026-12-03T01:02:00"),
        ("resets 3:45pm", "2026-12-02T15:47:00"),
        ("resets 12:00pm", "2026-12-02T12:02:00"),
        ("resets Mon 12:00am", "2026-12-07T00:02:00"),
        ("resets Wed 1:00am", "2026-12-09T01:02:00"),
    ],
)
def test_reset_time_is_the_next_local_occurrence_plus_margin(text: str, expected: str) -> None:
    assert waiting.reset_time(text, local(NOW)) == local(expected)


def test_reset_time_from_unix_suffix_and_absent() -> None:
    at = waiting.reset_time("usage limit reached|1796180400", local(NOW))
    assert at == dt.datetime.fromtimestamp(1796180400).astimezone() + waiting.RESET_MARGIN
    assert waiting.reset_time("You've hit your session limit", local(NOW)) is None


@pytest.mark.parametrize(
    ("value", "seconds"), [("8h", 28800), ("90m", 5400), ("1h30m", 5400), ("45s", 45), ("600", 600)]
)
def test_durations(value: str, seconds: int) -> None:
    assert waiting.parse_duration(value, 1) == seconds
    assert waiting.parse_duration(None, 7) == 7


def test_bad_duration_is_refused() -> None:
    with pytest.raises(ValueError):
        waiting.parse_duration("soon", 1)


def test_backoff_without_reset_and_budget() -> None:
    plan = waiting.WaitPlan(max_wait_s=8 * 3600)
    limit = waiting.Limit("You've hit your session limit")
    waits = []
    for _ in range(5):
        wait, _why = plan.next_wait(limit, local(NOW))
        waits.append(wait)
        plan.record(wait)
    assert waits == [900, 1800, 3600, 3600, 3600]
    plan.session_ok()
    assert plan.next_wait(limit, local(NOW))[0] == 900
    small = waiting.WaitPlan(max_wait_s=3600)
    assert small.next_wait(limit, local(NOW))[0] == 900
    small.record(900)
    assert small.next_wait(limit, local(NOW))[0] == 1800
    small.record(1800)
    assert small.next_wait(limit, local(NOW))[0] is None


def test_reset_beyond_budget_stops_at_once() -> None:
    plan = waiting.WaitPlan(max_wait_s=3600)
    limit = waiting.Limit("weekly", resets_at=local("2026-12-07T00:02:00"))
    wait, why = plan.next_wait(limit, local(NOW))
    assert wait is None and "beyond the wait budget" in why


# --- live view ----------------------------------------------------------------------------


class Out:
    def __init__(self) -> None:
        self.text = ""

    def write(self, value: str) -> int:
        self.text += value
        return len(value)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def tool_event(name: str, **tool_input: str) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]},
    }


@pytest.mark.parametrize(
    ("name", "tool_input", "step"),
    [
        ("Read", {"file_path": "src/a.py"}, "reading"),
        ("Edit", {"file_path": "src/a.py"}, "editing"),
        ("Bash", {"command": "uv run pytest tests/acceptance"}, "testing"),
        ("Bash", {"command": "uv run ruff check ."}, "checking"),
        ("Bash", {"command": ".venv/bin/python harness/verify_feature.py F031"}, "verifying"),
        ("Bash", {"command": "git commit -m 'F031: x'"}, "committing"),
        ("Bash", {"command": "git status"}, "reading"),
    ],
)
def test_steps_from_tool_use(name: str, tool_input: dict[str, str], step: str) -> None:
    assert session_view.describe(name, tool_input)[0] == step


def test_live_view_lines_state_and_silence(tmp_path: Path) -> None:
    out = Out()
    view = session_view.LiveView(
        tmp_path, 3, "coding", "F031", "TASK", "0006-x", silence_warn_s=0, out=out
    )
    view.on_event(tool_event("Edit", file_path="src/pkg/domain/titles.py"))
    assert "[s3 F031 TASK | editing | 00:00 | Edit src/pkg/domain/titles.py]" in out.text
    state = session_view.read_live(tmp_path)
    assert state and state["feature"] == "F031" and state["pid"] == os.getpid()
    view.tick()
    view.tick()
    assert out.text.count("no agent activity") == 1  # once per silence period
    view.on_event({"type": "user"})
    view.tick()
    assert out.text.count("no agent activity") == 2


def test_area_of_feature() -> None:
    assert session_view.area_of({"reqs": ["REQ-TASK-004", "REQ-PLAN-001"]}) == "TASK"
    assert session_view.area_of({"reqs": []}) == "-"


# --- notifications --------------------------------------------------------------------------


def fake_osascript(tmp_path: Path) -> tuple[Path, Path]:
    log = tmp_path / "osascript.log"
    script = tmp_path / "osascript"
    script.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n', encoding="utf-8")
    script.chmod(0o755)
    return script, log


def test_notify_runs_osascript_and_can_be_switched_off(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    script, log = fake_osascript(tmp_path)
    monkeypatch.setenv("HARNESS_OSASCRIPT", str(script))
    monkeypatch.delenv("HARNESS_NOTIFY", raising=False)
    assert notify.notify("Harness loop stopped", 'done "quoted"')
    assert (
        'display notification "done \\"quoted\\"" with title "Harness loop stopped"'
        in log.read_text()
    )
    assert not notify.notify("t", "m", False)
    monkeypatch.setenv("HARNESS_NOTIFY", "0")
    assert not notify.notify("t", "m")
    monkeypatch.setenv("HARNESS_NOTIFY", "1")
    monkeypatch.setenv("HARNESS_OSASCRIPT", str(tmp_path / "missing"))
    assert not notify.notify("t", "m")  # a failing osascript is never fatal


# --- the loop -------------------------------------------------------------------------------


def limit_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {
        "HARNESS_NOW": NOW,
        "HARNESS_SLEEP": f"record:{tmp_path / 'sleeps'}",
        **extra,
    }


def sleeps(tmp_path: Path) -> list[int]:
    path = tmp_path / "sleeps"
    return [int(x) for x in path.read_text().split()] if path.exists() else []


def test_usage_limit_waits_for_reset_without_using_attempts(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(
        tmp_path / "fake",
        [{"kind": "usage_limit"}, {"kind": "usage_limit"}, {"kind": "pass"}],
    )
    result = run_loop(repo, fake, MAX_ATTEMPTS="1", STALL_LIMIT="1", **limit_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "stopped because: change_complete" in result.stdout
    assert sleeps(tmp_path) == [6720, 6720]  # 02:10 until 04:02, twice
    records = sessions(repo)
    limited = [r for r in records if r.get("event") == "usage_limit"]
    assert len(limited) == 2
    assert limited[0]["verify"] == "interrupted" and limited[0]["feature"] == "F002"
    assert limited[0]["limit_text"].startswith("You've hit your session limit")
    assert limited[0]["resets_at"].startswith("2026-12-02T04:02")
    assert limited[0]["wait_s"] == 6720
    assert repo.feature("F002")["status"] == "done"
    assert "blocked" not in result.stdout.split("Loop summary")[1]
    assert "usage limits:    2, waited 3 h 44 min" in result.stdout
    assert "until 04:02" in result.stdout


def test_backoff_then_stop_with_summary(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit", "reset": None}])
    result = run_loop(repo, fake, **limit_env(tmp_path, HARNESS_MAX_WAIT="1h"))
    assert result.returncode == 1
    assert sleeps(tmp_path) == [900, 1800]
    assert "stopped because: usage_limit" in result.stdout
    assert "waited 45 min" in result.stdout
    assert len(fake.calls()) == 3
    assert repo.feature("F002")["status"] == "todo"


def test_weekly_reset_beyond_budget_stops_at_once(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit", "reset": "Mon 12:00am"}])
    result = run_loop(repo, fake, **limit_env(tmp_path))
    assert result.returncode == 1
    assert sleeps(tmp_path) == []
    assert "stopped because: usage_limit" in result.stdout
    assert "2026-12-07T00:02" in result.stdout


def test_limit_on_stderr_is_recognized(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit", "channel": "stderr"}, {"kind": "pass"}])
    result = run_loop(repo, fake, **limit_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert sessions(repo)[0]["event"] == "usage_limit"


def test_interrupted_work_is_continued_and_dirty_tree_accepted(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit", "dirty": True}, {"kind": "pass"}])
    result = run_loop(repo, fake, **limit_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    calls = fake.calls()
    assert "interrupted by the usage limit at" in calls[1]["prompt"]
    assert "Your feature for this session: F002" in calls[1]["prompt"]
    assert "interrupted by the usage limit at" not in calls[0]["prompt"]


def test_restart_after_limit_accepts_dirty_tree_only_then(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    first = Fake(tmp_path / "one", [{"kind": "usage_limit", "dirty": True, "reset": None}])
    stopped = run_loop(repo, first, **limit_env(tmp_path, HARNESS_MAX_WAIT="0"))
    assert "stopped because: usage_limit" in stopped.stdout
    assert not common.is_clean(repo.path)
    second = Fake(tmp_path / "two", [{"kind": "pass"}])
    resumed = run_loop(repo, second, **limit_env(tmp_path))
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    assert "interrupted by the usage limit at" in second.calls()[0]["prompt"]
    # A dirty tree without a logged interruption is still refused.
    repo.write("src/stray.py", "X = 1\n")
    common.append_jsonl(
        repo.path / "harness/logs/sessions.jsonl", {"change": "0001-toy", "role": "coding"}
    )
    refused = run_loop(repo, Fake(tmp_path / "three", [{"kind": "pass"}]))
    assert refused.returncode == 2 and "not clean" in refused.stderr


def test_dirty_tree_without_limit_still_stops(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "dirty"}])
    result = run_loop(repo, fake)
    assert "stopped because: dirty_tree" in result.stdout


def test_failed_session_keeps_error_text(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "error"}])
    run_loop(repo, fake, MAX_SESSIONS="1")
    record = sessions(repo)[0]
    assert "event" not in record and "fake error" in record["error_text"]


def test_streamed_progress_logs_and_summary(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    result = run_loop(repo, fake)
    assert result.returncode == 0, result.stdout + result.stderr
    argv = fake.calls()[0]["argv"]
    assert argv[argv.index("--output-format") + 1] == "stream-json" and "--verbose" in argv
    assert "[s1 F002 CORE | editing |" in result.stdout
    assert "| verifying |" in result.stdout
    assert "F002 passed" in result.stdout and "done 1/2, remaining 1, blocked 0" in result.stdout
    session_id = sessions(repo)[0]["session_id"]
    stream = repo.path / f"harness/logs/sessions/{session_id}.jsonl"
    events = [json.loads(line)["event"]["type"] for line in stream.read_text().splitlines()]
    assert events[0] == "system" and "assistant" in events and events[-1] == "result"
    assert not (repo.path / session_view.LIVE_STATE).exists()  # cleared at the end


def test_silent_agent_is_reported(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "silent", "sleep": 2.5}])
    result = run_loop(repo, fake, MAX_SESSIONS="1", HARNESS_SILENCE_WARN="1s")
    assert "warning: no agent activity" in result.stdout


def test_loop_notifies_when_it_stops(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    script, log = fake_osascript(tmp_path)
    fake = Fake(tmp_path / "fake", [{"kind": "pass"}])
    run_loop(repo, fake, HARNESS_NOTIFY="1", HARNESS_OSASCRIPT=str(script))
    text = log.read_text()
    assert "Harness loop stopped" in text and "change_complete" in text
    log.unlink()
    run_loop(repo, Fake(tmp_path / "f2", [{"kind": "pass"}]), HARNESS_OSASCRIPT=str(script))
    assert not log.exists()  # HARNESS_NOTIFY=0 from the test environment


def test_long_wait_notifies(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    script, log = fake_osascript(tmp_path)
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit"}, {"kind": "pass"}])
    run_loop(repo, fake, HARNESS_NOTIFY="1", HARNESS_OSASCRIPT=str(script), **limit_env(tmp_path))
    assert "Harness loop waiting" in log.read_text()


# --- status.py ------------------------------------------------------------------------------


def test_status_shows_progress_and_live_state(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    quiet = run_script(repo.path, "status.py", "--json")
    data = json.loads(quiet.stdout)
    assert data["features"]["total"] == 2 and data["live"] is None
    session_view.write_live(
        repo.path,
        {
            "pid": os.getpid(),
            "session": 4,
            "role": "coding",
            "feature": "F002",
            "area": "CORE",
            "step": "testing",
            "elapsed_s": 75,
            "quiet_s": 3,
            "last_action": "Bash uv run pytest",
        },
    )
    shown = run_script(repo.path, "status.py")
    assert "live: session 4 coding F002 CORE | testing | 01:15 | Bash uv run pytest" in shown.stdout
    watch = run_script(repo.path, "status.py", "--watch", "--interval", "0", "--count", "2")
    assert watch.stdout.count("live: session 4") == 2
    session_view.write_live(repo.path, {"pid": 999999999, "session": 5})
    assert json.loads(run_script(repo.path, "status.py", "--json").stdout)["live"] is None


# --- plan.py --------------------------------------------------------------------------------


def test_plan_waits_and_resumes_after_limit(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.git("switch", "-q", "main")
    fake = Fake(tmp_path / "fake", [{"kind": "usage_limit", "dirty": True}, {"kind": "noop"}])
    result = run_script(
        toy.path,
        "plan.py",
        "Add a greeting",
        "--class",
        "major",
        env={**fake.env, **limit_env(tmp_path)},
        role="owner",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert sleeps(tmp_path) == [6720]
    calls = fake.calls()
    assert len(calls) == 2 and "interrupted by the usage limit at" in calls[1]["prompt"]
    assert "Mode: draft." in calls[1]["prompt"]
    records = sessions(toy)
    assert records[0]["event"] == "usage_limit" and "event" not in records[1]


def test_plan_stops_on_limit_and_accepts_dirty_tree_on_restart(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.git("switch", "-q", "main")
    fake = Fake(tmp_path / "one", [{"kind": "usage_limit", "dirty": True, "reset": None}])
    stopped = run_script(
        toy.path,
        "plan.py",
        "Add a greeting",
        "--class",
        "major",
        env={**fake.env, **limit_env(tmp_path, HARNESS_MAX_WAIT="0")},
        role="owner",
    )
    assert stopped.returncode == 1 and "planner stopped" in stopped.stdout
    assert not common.is_clean(toy.path)
    again = Fake(tmp_path / "two", [{"kind": "noop"}])
    resumed = run_script(
        toy.path,
        "plan.py",
        "continue",
        "--change",
        "0002",
        env={**again.env, **limit_env(tmp_path)},
        role="owner",
    )
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    assert "interrupted by the usage limit at" in again.calls()[0]["prompt"]


# --- A: toy repositories never see the repository's own questions --------------------------


def test_toy_questions_have_only_the_header(toy: ToyRepo) -> None:
    text = toy.read("harness/questions.md")
    assert text.endswith("<!-- Entries start below this line. -->\n")  # no entries copied
    header = (ROOT / "harness/questions.md").read_text(encoding="utf-8").split("<!-- Entries")[0]
    assert text.startswith(header)


# --- gate 2 review findings -------------------------------------------------------------


def test_reset_in_the_past_falls_back_to_backoff() -> None:
    plan = waiting.WaitPlan()
    stale = waiting.Limit("usage limit reached|1600000000", resets_at=local("2020-09-13T14:28:00"))
    assert plan.next_wait(stale, local(NOW))[0] == 900  # never a zero wait, no busy loop


def test_reset_on_a_neighboring_line_and_hour_limit_form() -> None:
    limit = waiting.classify_limit(["5-hour limit reached\nresets 3pm"], local(NOW))
    assert limit is not None and limit.resets_at == local("2026-12-02T15:02:00")
    later = waiting.classify_limit(
        ["Claude usage limit reached. Your limit will reset at 7pm"], local(NOW)
    )
    assert later is not None and later.resets_at == local("2026-12-02T19:02:00")


def test_passed_session_with_limit_is_not_an_interruption(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "pass_then_limit"}, {"kind": "pass"}])
    result = run_loop(repo, fake, **limit_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    first = sessions(repo)[0]
    assert first["verify"] == "passed" and "event" not in first
    assert "interrupted by the usage limit at" not in fake.calls()[1]["prompt"]


def test_agent_text_never_triggers_the_limit_path(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "agent_says_limit"}])
    run_loop(repo, fake, MAX_SESSIONS="1", **limit_env(tmp_path))
    record = sessions(repo)[0]
    assert "event" not in record and record["verify"] == "failed"
    assert sleeps(tmp_path) == []


def test_stream_without_result_event_is_a_failed_session(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    fake = Fake(tmp_path / "fake", [{"kind": "no_result"}])
    run_loop(repo, fake, MAX_SESSIONS="1")
    record = sessions(repo)[0]
    assert record["stop_reason"] == "error" and "no result event" in record["error"]


def test_changed_tree_after_limit_is_refused(toy_factory, tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = loop_repo(toy_factory)
    first = Fake(tmp_path / "one", [{"kind": "usage_limit", "dirty": True, "reset": None}])
    run_loop(repo, first, **limit_env(tmp_path, HARNESS_MAX_WAIT="0"))
    record = sessions(repo)[-1]
    assert record["event"] == "usage_limit" and record["dirty_files"] == ["progress.md"]
    repo.write("src/owner_edit.py", "X = 1\n")  # the owner touched the tree after the stop
    refused = run_loop(repo, Fake(tmp_path / "two", [{"kind": "pass"}]))
    assert refused.returncode == 2 and "not clean" in refused.stderr


def test_plan_refuses_dirty_tree_without_interruption(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.write("src/stray.py", "X = 1\n")
    fake = Fake(tmp_path / "fake", [{"kind": "noop"}])
    refused = run_script(
        toy.path, "plan.py", "notes", "--change", "0001", env=fake.env, role="owner"
    )
    assert refused.returncode == 2 and "not clean" in refused.stderr
    assert fake.calls() == []


def test_notify_setting_as_string() -> None:
    assert not notify.enabled("false") and notify.enabled("true")
