"""H20 (prompt versions) and the other quality gates: secret scan, lock trailers, PR gate,
git hooks and check_all."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from envtools import clean_env

from conftest import ROOT, ToyRepo, run_script

PROMPT = (
    "---\nname: coach\nversion: {version}\ninputs: [message]\noutput_schema: reply\n---\n{body}\n"
)
PROMPT_PATH = "src/toy/agent/prompts/coach.md"


def checks(repo: ToyRepo, script: str, *args: str, **kwargs):  # type: ignore[no-untyped-def]
    return run_script(repo.path, f"checks/{script}", *args, **kwargs)


LLM_DECLARED = "[layers]\norder = []\n\n[llm]\nenabled = true\n"


def with_prompt_on_main(repo: ToyRepo) -> None:
    repo.git("switch", "-q", "main")
    repo.write("config/architecture.toml", LLM_DECLARED)
    repo.write(PROMPT_PATH, PROMPT.format(version="1.0.0", body="Be kind."))
    repo.commit("add prompt")
    repo.git("switch", "-q", "change/0001-toy")
    repo.git("merge", "-q", "--no-edit", "main")


def prompt_report(repo: ToyRepo) -> dict:  # type: ignore[type-arg]
    return json.loads(checks(repo, "prompt_versions.py", "--json").stdout)


def test_h20_prompt_check_is_not_active_without_declared_llm_use(toy: ToyRepo) -> None:
    toy.write(PROMPT_PATH, PROMPT.format(version="1.0.0", body="Be kind."))
    result = checks(toy, "prompt_versions.py")
    assert result.returncode == 0 and "INV-013 not active" in result.stdout
    assert prompt_report(toy) == {
        "ok": True,
        "active": False,
        "errors": [],
        "warnings": [],
        "changed": [],
    }


def test_h20_unchanged_prompt_passes(toy: ToyRepo) -> None:
    with_prompt_on_main(toy)
    report = prompt_report(toy)
    assert report["ok"] and report["changed"] == []


def test_h20_body_change_without_version_bump_fails(toy: ToyRepo) -> None:
    with_prompt_on_main(toy)
    toy.write(PROMPT_PATH, PROMPT.format(version="1.0.0", body="Be very kind."))
    result = checks(toy, "prompt_versions.py")
    assert result.returncode == 1 and "version did not increase" in result.stdout


def test_h20_version_bump_passes_but_warns_without_eval_note(toy: ToyRepo) -> None:
    with_prompt_on_main(toy)
    toy.write(PROMPT_PATH, PROMPT.format(version="1.1.0", body="Be very kind."))
    report = prompt_report(toy)
    assert report["ok"] and report["changed"] == [PROMPT_PATH]
    assert any("no eval run" in w for w in report["warnings"])
    toy.write(
        "changes/0001-toy/review.md",
        "# review\n\nEval run: evals/results/x.jsonl, pass^k 0.9 vs baseline 0.88.\n",
    )
    assert prompt_report(toy)["warnings"] == []


def test_h20_lower_version_and_bad_front_matter_fail(toy: ToyRepo) -> None:
    with_prompt_on_main(toy)
    toy.write(PROMPT_PATH, PROMPT.format(version="0.9.0", body="Be kind."))
    assert "version went down" in "\n".join(prompt_report(toy)["errors"])
    toy.write(PROMPT_PATH, "---\nname: coach\nversion: one\n---\nx\n")
    errors = "\n".join(prompt_report(toy)["errors"])
    assert "not semver" in errors and "lacks 'inputs'" in errors


def fake_secrets() -> dict[str, str]:
    # Built at run time so this file itself never contains a matching literal.
    return {
        "github-token": "gh" + "p_" + "a1B2" * 9,
        "private-key": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "anthropic-key": "sk-" + "ant-" + "x" * 30,
        "telegram-bot-token": "1234567890:" + "AA" + "b" * 33,
        "generic-secret": "api_key = '" + "Z" * 24 + "'",
    }


@pytest.mark.parametrize("rule", list(fake_secrets()))
def test_secret_scan_finds_secrets(toy: ToyRepo, rule: str) -> None:
    toy.write("src/toy/config.py", f"VALUE = {fake_secrets()[rule]!r}\n")
    result = checks(toy, "secret_scan.py", "--json")
    findings = json.loads(result.stdout)
    assert result.returncode == 1
    assert any(f["path"] == "src/toy/config.py" and f["rule"].startswith(rule) for f in findings), (
        findings
    )


def test_secret_scan_clean_and_allowlist(toy: ToyRepo) -> None:
    assert checks(toy, "secret_scan.py").returncode == 0
    toy.write("src/toy/config.py", f"VALUE = {fake_secrets()['github-token']!r}\n")
    toy.write("harness/checks/secret_allowlist.txt", "src/toy/config.py:github-token\n")
    assert checks(toy, "secret_scan.py").returncode == 0


def test_personal_data_paths_patterns_and_private_denylist(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    toy.write(
        "harness/checks/personal_data_denylist.txt",
        (ROOT / "harness/checks/personal_data_denylist.txt").read_text(),
    )
    toy.write("notes/.obsidian/workspace.json", "{}\n")
    toy.write(
        "tests/fixtures.py", "USER = 'jana." + "novak@" + "gmail.com'\nOK = 'a@example.invalid'\n"
    )
    private = tmp_path / "private.txt"
    secret_name = "Zuzana Testovacia"
    private.write_text(f"# my names\n{secret_name}\n", encoding="utf-8")
    toy.write("src/toy/data.py", f"OWNER = '{secret_name}'\n")
    result = checks(toy, "secret_scan.py", env={"HARNESS_PRIVATE_DENYLIST": str(private)})
    assert result.returncode == 1
    out = result.stdout
    assert "notes/.obsidian/workspace.json:1: personal-data-path" in out
    assert "tests/fixtures.py:1: personal-data" in out and "tests/fixtures.py:2" not in out
    assert "src/toy/data.py:1: private denylist entry #1 INV-017" in out
    assert secret_name not in out and secret_name.lower() not in out


def test_secret_scan_staged_mode(toy: ToyRepo) -> None:
    toy.write("src/toy/config.py", f"VALUE = {fake_secrets()['github-token']!r}\n")
    assert checks(toy, "secret_scan.py", "--staged").returncode == 0
    toy.git("add", "src/toy/config.py")
    assert checks(toy, "secret_scan.py", "--staged").returncode == 1


def test_lock_trailer_history(toy: ToyRepo) -> None:
    assert (
        checks(toy, "lock_trailers.py").returncode == 1
    )  # the fixture's lock commit has no trailer
    toy.git("switch", "-q", "main")
    toy.git("switch", "-q", "-c", "change/0002-other")
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.lock()
    toy.git("add", "-A")
    toy.git("commit", "-q", "-m", "relock", "--trailer", "Harness-Lock: owner")
    assert checks(toy, "lock_trailers.py").returncode == 0
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.lock()
    toy.commit("sneaky relock")
    result = checks(toy, "lock_trailers.py")
    assert result.returncode == 1 and "sneaky relock" in result.stdout


def test_lock_trailer_allows_frozen_additions(toy: ToyRepo) -> None:
    toy.git("switch", "-q", "main")
    toy.git("switch", "-q", "-c", "change/0002-other")
    toy.git("merge", "-q", "--no-edit", "change/0001-toy")
    toy.git("switch", "-q", "change/0001-toy")
    assert run_script(toy.path, "verify_feature.py", "F001", role="coding").returncode == 0
    toy.git("switch", "-q", "change/0002-other")
    toy.git("merge", "-q", "--no-edit", "change/0001-toy")
    errors = json.loads(checks(toy, "lock_trailers.py", "--json").stdout)["errors"]
    assert not [e for e in errors if "verified" in e], errors


def message_file(tmp_path, text: str):  # type: ignore[no-untyped-def]
    path = tmp_path / "MSG"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_lock_trailer_commit_msg_mode(toy: ToyRepo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    plain = message_file(tmp_path, "F001: work\n")
    assert checks(toy, "lock_trailers.py", "--commit-msg", plain).returncode == 0
    toy.write("INVARIANTS.md", toy.read("INVARIANTS.md") + "\n")
    toy.lock()
    toy.git("add", "-A")
    refused = checks(toy, "lock_trailers.py", "--commit-msg", plain)
    assert refused.returncode == 1 and "Harness-Lock: owner" in refused.stdout
    trailer = message_file(tmp_path, "relock\n\nHarness-Lock: owner\n")
    assert checks(toy, "lock_trailers.py", "--commit-msg", trailer, role="owner").returncode == 0
    agent = checks(toy, "lock_trailers.py", "--commit-msg", trailer, role="coding")
    assert agent.returncode == 1 and "only the owner" in agent.stdout


def test_pr_gate(toy: ToyRepo) -> None:
    approved = checks(toy, "pr_gate.py")
    assert approved.returncode == 1 and "run change.py close" in approved.stdout
    proposal = toy.read("changes/0001-toy/proposal.md").replace(
        "status: approved", "status: implemented"
    )
    toy.write(
        "changes/0001-toy/proposal.md",
        proposal.replace("implemented_at: null", "implemented_at: 2026-11-28T10:00:00+00:00"),
    )
    toy.set_approval("0001-toy", implemented="2026-11-28T10:00:00+00:00")
    assert checks(toy, "pr_gate.py").returncode == 0
    assert checks(toy, "pr_gate.py", "--branch", "feature/x").returncode == 1
    bootstrap = checks(toy, "pr_gate.py", "--branch", "harness/bootstrap")
    assert bootstrap.returncode == 1 and "0000-harness" in bootstrap.stdout


def git_hooked(
    repo: ToyRepo, *args: str, role: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = clean_env()
    if role:
        env["HARNESS_ROLE"] = role
    return subprocess.run(
        ["git", *args], cwd=repo.path, env=env, capture_output=True, text=True, check=False
    )


@pytest.fixture
def hooked(toy: ToyRepo) -> ToyRepo:
    toy.git("config", "core.hooksPath", str(ROOT / "harness/git-hooks"))
    return toy


def test_pre_commit_accepts_normal_commit(hooked: ToyRepo) -> None:
    hooked.write("src/toy/extra.py", "X = 1\n")
    hooked.write("progress.md", hooked.read("progress.md") + "\n## more\n")
    hooked.git("add", "-A")
    result = git_hooked(hooked, "commit", "-q", "-m", "F001: extra")
    assert result.returncode == 0, result.stderr


def test_pre_commit_refuses_rewritten_progress(hooked: ToyRepo) -> None:
    hooked.write("progress.md", hooked.read("progress.md").replace("Append-only", "Editable", 1))
    hooked.git("add", "-A")
    result = git_hooked(hooked, "commit", "-q", "-m", "F001: edit")
    assert result.returncode != 0 and "append-only" in result.stderr


def test_pre_commit_refuses_secret_integrity_and_lint(hooked: ToyRepo) -> None:
    hooked.write("src/toy/config.py", f"VALUE = {fake_secrets()['github-token']!r}\n")
    hooked.git("add", "-A")
    secret = git_hooked(hooked, "commit", "-q", "-m", "F001: secret")
    assert secret.returncode != 0 and "github-token" in secret.stderr
    hooked.git("reset", "-q")
    (hooked.path / "src/toy/config.py").unlink()
    hooked.write("specs/core.md", hooked.read("specs/core.md") + "\n")
    hooked.git("add", "-A")
    tampered = git_hooked(hooked, "commit", "-q", "-m", "F001: tamper")
    assert tampered.returncode != 0 and "integrity lock differs" in tampered.stderr
    hooked.git("checkout", "-q", "HEAD", "--", "specs/core.md")
    hooked.write("src/toy/ugly.py", "import os\nx=1\n")
    hooked.git("add", "-A")
    ugly = git_hooked(hooked, "commit", "-q", "-m", "F001: ugly")
    assert ugly.returncode != 0 and "ruff" in ugly.stderr


def test_commit_msg_hook_requires_trailer_for_relock(hooked: ToyRepo) -> None:
    hooked.write("INVARIANTS.md", hooked.read("INVARIANTS.md") + "\n")
    hooked.lock()
    hooked.git("add", "-A")
    refused = git_hooked(hooked, "commit", "-q", "-m", "relock")
    assert refused.returncode != 0 and "Harness-Lock: owner" in refused.stdout + refused.stderr
    accepted = git_hooked(
        hooked, "commit", "-q", "-m", "relock", "--trailer", "Harness-Lock: owner", role="owner"
    )
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr


CORE_STEPS = [
    "ruff",
    "format",
    "pyright",
    "imports",
    "pytest",
    "integrity",
    "trace",
    "change",
    "secrets",
    "security",
    "lock",
    "docs",
]


def test_check_all_steps(toy: ToyRepo) -> None:
    listed = run_script(toy.path, "check_all.py", "--list").stdout.split()
    assert listed == CORE_STEPS
    ok = run_script(toy.path, "check_all.py", "--steps", "integrity,trace,secrets,change")
    assert ok.returncode == 0, ok.stdout
    toy.write("src/toy/config.py", f"VALUE = {fake_secrets()['github-token']!r}\n")
    failed = run_script(toy.path, "check_all.py", "--steps", "integrity,secrets")
    assert failed.returncode == 1 and "FAILED (secrets)" in failed.stdout
    assert run_script(toy.path, "check_all.py", "--steps", "nope").returncode == 2


def test_check_all_llm_steps_exist_only_with_declared_llm_use(toy: ToyRepo) -> None:
    inactive = run_script(toy.path, "check_all.py", "--steps", "evals")
    assert inactive.returncode == 2
    assert "not active" in inactive.stdout + inactive.stderr
    toy.write("config/architecture.toml", LLM_DECLARED)
    listed = run_script(toy.path, "check_all.py", "--list").stdout.split()
    assert listed == [*CORE_STEPS, "prompts", "evals"]
    ok = run_script(toy.path, "check_all.py", "--steps", "prompts,evals")
    assert ok.returncode == 0, ok.stdout
    assert "SKIPPED evals" in ok.stdout


def test_pr_gate_requires_a_valid_change(toy: ToyRepo) -> None:
    proposal = toy.read("changes/0001-toy/proposal.md").replace(
        "status: approved", "status: implemented"
    )
    toy.write(
        "changes/0001-toy/proposal.md",
        proposal.replace("## Out of scope\n\nEverything else.\n", ""),
    )
    result = checks(toy, "pr_gate.py")
    assert result.returncode == 1 and "change.py validate 0001" in result.stdout


def test_pr_gate_accepts_valid_retroactive_bootstrap(toy: ToyRepo) -> None:
    import shutil

    shutil.copytree(
        Path(__file__).parent / "fixtures/0000-harness", toy.path / "changes/0000-harness"
    )
    toy.set_approval("0000-harness", final="merged", retroactive=True)
    result = checks(toy, "pr_gate.py", "--branch", "harness/bootstrap")
    assert result.returncode == 0, result.stdout


def test_secret_scan_covers_input_material(toy: ToyRepo) -> None:
    """Change 0005: docs/inputs/ is skipped by the linters, never by the scan (INV-006, INV-017)."""
    toy.write("docs/inputs/legacy/notes.md", f"token: {fake_secrets()['github-token']}\n")
    result = checks(toy, "secret_scan.py", "--json")
    assert result.returncode == 1
    assert any(f["path"] == "docs/inputs/legacy/notes.md" for f in json.loads(result.stdout))


def test_pre_commit_lint_honors_excludes_for_staged_files(hooked: ToyRepo) -> None:
    """Change 0005: ruff ignored extend-exclude for the explicitly passed staged files."""
    hooked.write(
        "pyproject.toml",
        hooked.read("pyproject.toml") + '\n[tool.ruff]\nextend-exclude = ["docs/inputs"]\n',
    )
    hooked.write("docs/inputs/legacy/test_old.py", "import os\nx=1\n")
    hooked.lock()
    hooked.git("add", "-A")
    result = git_hooked(
        hooked, "commit", "-q", "-m", "inputs", "--trailer", "Harness-Lock: owner", role="owner"
    )
    assert result.returncode == 0, result.stderr
    hooked.write("src/toy/ugly.py", "import os\nx=1\n")
    hooked.git("add", "-A")
    ugly = git_hooked(hooked, "commit", "-q", "-m", "F001: ugly")
    assert ugly.returncode != 0 and "ruff" in ugly.stderr
