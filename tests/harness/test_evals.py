"""H22: the eval runner on a dummy target: pass^k, pass@k, judge, baseline regression."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from envtools import clean_env

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "evals/run_evals.py"

TARGET = """
import json

def target(scenario, context):
    behavior = scenario["input"]["behavior"]
    run = context["run"]
    if behavior == "good":
        return "Hello Alice, keep going."
    if behavior == "flaky":            # passes only on even runs
        return "Hello Alice" if run % 2 == 0 else "Hi there"
    if behavior == "bad":
        return "Hi there"
    if behavior == "json":
        return json.dumps({"reply": "Hello Alice"})
    if behavior == "long":
        return "x" * 500
    if behavior == "crash":
        raise RuntimeError("boom")
    raise ValueError(behavior)

def judge(prompt):
    assert "<<<DATA response" in prompt
    return '{"score": 0.9, "reason": "warm"}' if "keep going" in prompt else '{"score": 0.2, "reason": "cold"}'
"""


def scenario(sid: str, behavior: str, k: int = 4, extra: str = "") -> str:
    return (
        f'id = "{sid}"\narea = "CORE"\nprompt = "coach"\nk = {k}\n{extra}\n'
        f'[input]\nbehavior = "{behavior}"\n\n[[checks]]\ntype = "contains"\nvalue = "Alice"\n'
    )


def make_repo(tmp_path: Path, scenarios: dict[str, str]) -> Path:
    root = tmp_path / "repo"
    (root / "evals/scenarios").mkdir(parents=True)
    (root / "evals/fixtures").mkdir()
    (root / "evals/judge.md").write_text(
        (ROOT / "evals/judge.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (root / "dummy_target.py").write_text(TARGET, encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[tool.harness.evals]\ntarget = "dummy_target:target"\njudge = "dummy_target:judge"\nthreshold = 0.05\n',
        encoding="utf-8",
    )
    for name, text in scenarios.items():
        (root / f"evals/scenarios/{name}.toml").write_text(text, encoding="utf-8")
    return root


def run(root: Path, *args: str, role: str | None = None) -> tuple[int, dict[str, Any], str]:
    env = clean_env()
    if role:
        env["HARNESS_ROLE"] = role
    proc = subprocess.run(
        [sys.executable, str(RUNNER), *args, "--json"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    return proc.returncode, data, proc.stderr


def test_h22_pass_pow_k_and_pass_at_k(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        {
            "a": scenario("good", "good"),
            "b": scenario("flaky", "flaky"),
            "c": scenario("bad", "bad"),
        },
    )
    code, data, _ = run(root, "--offline")
    scenarios = data["scenarios"]
    assert scenarios["good"] == {"pass_pow_k": 1.0, "pass_at_k": 1.0, "passes": 4, "k": 4}
    assert scenarios["flaky"] == {"pass_pow_k": 0.0, "pass_at_k": 1.0, "passes": 2, "k": 4}
    assert scenarios["bad"] == {"pass_pow_k": 0.0, "pass_at_k": 0.0, "passes": 0, "k": 4}
    assert data["summary"]["pass_pow_k"] == pytest.approx(1 / 3, abs=1e-3)
    assert data["summary"]["pass_at_k"] == pytest.approx(2 / 3, abs=1e-3)
    assert code == 1  # no baseline and failing scenarios
    results = list((root / "evals/results").glob("*-offline.jsonl"))
    lines = [json.loads(line) for line in results[0].read_text(encoding="utf-8").splitlines()]
    assert sum(1 for line in lines if line["type"] == "run") == 12
    assert lines[-1]["type"] == "summary"


def test_h22_graders(tmp_path: Path) -> None:
    checks = {
        "json": scenario("json", "json", 1)
        + '\n[[checks]]\ntype = "json_schema"\nvalue = { type = "object", required = ["reply"] }\n',
        "long": scenario("long", "long", 1).replace('value = "Alice"', 'value = "x"')
        + '\n[[checks]]\ntype = "max_chars"\nvalue = 100\n',
        "neg": scenario("neg", "good", 1)
        + '\n[[checks]]\ntype = "not_contains"\nvalue = "alice"\nignore_case = true\n',
        "re": scenario("re", "good", 1) + '\n[[checks]]\ntype = "regex"\nvalue = "^Hello [A-Z]"\n',
        "crash": scenario("crash", "crash", 2),
    }
    _, data, _ = run(make_repo(tmp_path, checks), "--offline")
    assert {sid: s["pass_pow_k"] for sid, s in data["scenarios"].items()} == {
        "json": 1.0,
        "long": 0.0,
        "neg": 0.0,
        "re": 1.0,
        "crash": 0.0,
    }


def test_h22_regression_against_baseline(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {"a": scenario("good", "good"), "b": scenario("other", "good")})
    refused = run(root, "--offline", "--update-baseline")
    assert refused[0] == 2 and "owner only" in refused[2]
    code, _, _ = run(root, "--offline", "--update-baseline", role="owner")
    assert code == 0
    baseline = json.loads((root / "evals/baseline.json").read_text(encoding="utf-8"))
    assert baseline["modes"]["offline"]["scenarios"]["good"]["pass_pow_k"] == 1.0
    assert run(root, "--offline")[0] == 0
    (root / "evals/scenarios/b.toml").write_text(scenario("other", "flaky"), encoding="utf-8")
    code, data, _ = run(root, "--offline")
    assert code == 1
    assert any("other: pass^k 0.0 < baseline 1.0" in r for r in data["regressions"])
    assert any("aggregate pass^k" in r for r in data["regressions"])


def test_h22_judge_online_only(tmp_path: Path) -> None:
    judged = scenario("warm", "good", 2, extra='[judge]\nrubric = "Warm."\nmin_score = 0.7\n')
    cold = scenario("cold", "flaky", 2, extra='[judge]\nrubric = "Warm."\n').replace(
        'value = "Alice"', 'value = "H"'
    )
    root = make_repo(tmp_path, {"a": judged, "b": cold})
    _, offline, _ = run(root, "--offline")
    assert offline["scenarios"]["cold"]["pass_pow_k"] == 1.0  # judge skipped offline
    _, online, _ = run(root, "--online")
    assert online["scenarios"]["warm"]["pass_pow_k"] == 1.0
    assert online["scenarios"]["cold"]["pass_at_k"] == 0.0


def test_scenario_selection_and_validation(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {"a": scenario("good", "good"), "b": scenario("bad", "bad")})
    code, data, _ = run(root, "--offline", "--scenario", "good")
    assert code == 0 and list(data["scenarios"]) == ["good"]
    assert run(root, "--offline", "--scenario", "nope")[0] == 2
    (root / "evals/scenarios/c.toml").write_text('id = "Bad Id"\narea = "core"\n', encoding="utf-8")
    code, _, err = run(root, "--offline")
    assert code == 2 and "invalid scenarios" in err


def test_no_scenarios_is_ok_and_repository_evals_pass(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {})
    proc = subprocess.run(
        [sys.executable, str(RUNNER), "--offline"],
        cwd=root,
        env=clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0 and "no scenarios" in proc.stdout
    real = subprocess.run(
        [sys.executable, str(RUNNER), "--offline", "--no-results"],
        cwd=ROOT,
        env=clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert real.returncode == 0, real.stdout + real.stderr
