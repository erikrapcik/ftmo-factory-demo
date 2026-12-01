"""H23 (doctor on a fresh clone), H24 (generated docs), backlog and report."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from envtools import clean_env

import common
from conftest import ROOT, ToyRepo, run_script


def test_h24_permission_table_matches_matrix() -> None:
    text = (ROOT / "docs/harness.md").read_text(encoding="utf-8")
    assert common.render_permission_table() in text
    gen = common.load_harness_module("gen_docs")
    assert gen.render(text) == text


def test_h24_gen_docs_check_detects_drift(tmp_path: Path) -> None:
    gen = common.load_harness_module("gen_docs")
    stale = "<!-- BEGIN GENERATED: permission-matrix -->\nold\n<!-- END GENERATED: permission-matrix -->\n"
    assert gen.render(stale) != stale


def test_h23_doctor_green_on_fresh_clone_after_init(tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    clone.mkdir()
    for rel in common.repo_files(ROOT):
        target = clone / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    env = {k: v for k, v in clean_env().items() if not k.startswith(("VIRTUAL_ENV", "UV_PROJECT"))}
    env["UV_OFFLINE"] = "1"
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=clone, check=True)
    init = subprocess.run(
        ["./init.sh"], cwd=clone, env=env, capture_output=True, text=True, timeout=600, check=False
    )
    assert init.returncode == 0, init.stdout + init.stderr
    doctor = subprocess.run(
        [str(clone / ".venv/bin/python"), "harness/doctor.py", "--json"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    checks = json.loads(doctor.stdout)
    failed = [c for c in checks if c["status"] == "FAIL"]
    assert doctor.returncode == 0 and not failed, failed


def test_doctor_fails_on_disable_all_hooks(toy: ToyRepo) -> None:
    toy.write(".claude/settings.local.json", '{"disableAllHooks": true}')
    result = run_script(toy.path, "doctor.py", "--json")
    checks = {c["check"]: c for c in json.loads(result.stdout)}
    assert checks["local settings"]["status"] == "FAIL"
    assert result.returncode == 1


def test_backlog_add_idea_by_any_role(toy: ToyRepo) -> None:
    result = run_script(
        toy.path, "backlog.py", "add-idea", "Signed commits", "--kind", "harness", role="coding"
    )
    assert result.returncode == 0, result.stderr
    idea = toy.feature("F002")
    assert (idea["status"], idea["change"], idea["kind"], idea["passes"]) == (
        "idea",
        None,
        "harness",
        False,
    )
    assert run_script(toy.path, "backlog.py", "add-idea", "  ").returncode == 2
    listed = run_script(toy.path, "backlog.py", "list", "--status", "idea").stdout
    assert "F002" in listed and "F001" not in listed


def test_report_aggregates_logs(toy: ToyRepo) -> None:
    logs = toy.path / "harness/logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "hooks.jsonl").write_text(
        "\n".join(
            json.dumps(
                {"time": "2026-11-28", "decision": "block", "rule": "INV-001", "role": "coding"}
            )
            for _ in range(2)
        )
        + "\n",
        encoding="utf-8",
    )
    (logs / "sessions.jsonl").write_text(
        json.dumps(
            {
                "start": "2026-11-28",
                "role": "coding",
                "turns": 7,
                "cost_usd": 0.5,
                "stop_reason": "done",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    data = json.loads(run_script(toy.path, "report.py", "--json").stdout)
    assert data["sessions"]["turns"] == 7
    assert data["hook_blocks"]["by_rule"] == {"INV-001": 2}
    assert data["ratchet_candidates"]["repeated_blocks"] == {"INV-001": 2}
