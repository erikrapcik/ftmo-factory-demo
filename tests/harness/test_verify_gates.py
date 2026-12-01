"""Harness 1.4.0: security scan and diff size cap in verify_feature.py and check_all.py."""

from __future__ import annotations

import json
import re
import subprocess

from conftest import ToyRepo, run_script

INSECURE = (
    "import subprocess\n\n\ndef run(cmd: str) -> None:\n    subprocess.call(cmd, shell=True)\n"
)
LOW_ONLY = "import subprocess  # imported, never called\n\nX = subprocess\n"


def verify(repo: ToyRepo, *args: str) -> subprocess.CompletedProcess[str]:
    return run_script(repo.path, "verify_feature.py", *args, role="coding")


def set_verify(repo: ToyRepo, **values: object) -> None:
    """Add keys to the toy's [tool.harness.verify] table (TOML values via JSON literals)."""
    text = repo.read("pyproject.toml")
    for key in values:
        text = re.sub(rf"(?m)^{key} = .*\n", "", text)
    lines = "".join(f"{key} = {json.dumps(value)}\n" for key, value in values.items())
    repo.write(
        "pyproject.toml", text.replace("[tool.harness.verify]\n", "[tool.harness.verify]\n" + lines)
    )
    repo.lock()
    repo.commit("config")


def test_high_severity_finding_blocks_verification(toy: ToyRepo) -> None:
    toy.write("src/toy/shell.py", INSECURE)
    toy.commit("F001: shell helper")
    result = verify(toy, "F001")
    assert result.returncode == 1
    assert "FAILED at step 'security scan'" in result.stdout
    assert "B602" in result.stdout and "severity high" in result.stdout
    assert json.loads(toy.read("feature_list.json"))["features"][0]["status"] == "todo"
    log = [json.loads(x) for x in toy.read("harness/logs/verify.jsonl").splitlines()]
    assert log[-1]["step"] == "security scan"


def test_low_severity_finding_does_not_block(toy: ToyRepo) -> None:
    toy.write("src/toy/low.py", LOW_ONLY)
    toy.commit("F001: low")
    result = verify(toy, "F001")
    assert result.returncode == 0, result.stdout
    scan = run_script(toy.path, "checks/security_scan.py")
    assert scan.returncode == 0
    assert "info: src/toy/low.py:1: B404 severity low" in scan.stdout


def test_security_severity_is_configurable(toy: ToyRepo) -> None:
    set_verify(toy, security_severity="low")
    toy.write("src/toy/low.py", LOW_ONLY)
    toy.commit("F001: low")
    result = verify(toy, "F001")
    assert result.returncode == 1 and "FAILED at step 'security scan'" in result.stdout
    set_verify(toy, security_severity="off")
    assert run_script(toy.path, "checks/security_scan.py").returncode == 0


def test_nosec_marks_a_reviewed_exception(toy: ToyRepo) -> None:
    toy.write(
        "src/toy/shell.py",
        INSECURE.replace("shell=True)", "shell=True)  # nosec B602 fixed command, no input"),
    )
    toy.commit("F001: shell helper")
    assert verify(toy, "F001").returncode == 0


def test_check_all_has_a_security_step(toy: ToyRepo) -> None:
    toy.write("src/toy/shell.py", INSECURE)
    toy.commit("F001: shell helper")
    result = run_script(toy.path, "check_all.py", "--steps", "security")
    assert result.returncode == 1
    assert "FAILED  security" in result.stdout


def test_secret_in_feature_commit_blocks_verification(toy: ToyRepo) -> None:
    toy.write("src/toy/keys.py", 'KEY = "AKIA' + "B" * 16 + '"\n')
    toy.commit("F001: keys")
    result = verify(toy, "F001")
    assert result.returncode == 1
    assert "FAILED at step 'secret scan'" in result.stdout
    assert "src/toy/keys.py:1: aws-access-key" in result.stdout


def test_diff_over_the_cap_asks_to_split_the_feature(toy: ToyRepo) -> None:
    set_verify(toy, max_diff_lines=20)
    toy.write("src/toy/big.py", "".join(f"X{i} = {i}\n" for i in range(30)))
    toy.commit("F001: big")
    result = verify(toy, "F001")
    assert result.returncode == 1
    assert "FAILED at step 'diff size'" in result.stdout
    assert "split it" in result.stdout
    assert "src/toy/big.py" in result.stdout


def test_diff_cap_counts_only_the_features_own_commits(toy: ToyRepo) -> None:
    set_verify(toy, max_diff_lines=20)
    toy.write("src/toy/other.py", "".join(f"Y{i} = {i}\n" for i in range(40)))
    toy.commit("F002: another feature")
    toy.write("progress.md", toy.read("progress.md") + "\n" + "note\n" * 40)
    toy.commit("F001: progress")
    toy.write("src/toy/small.py", "Z = 1\n")
    toy.commit("F001: small")
    result = verify(toy, "F001")
    assert result.returncode == 0, result.stdout


def test_diff_cap_zero_turns_it_off(toy: ToyRepo) -> None:
    set_verify(toy, max_diff_lines=0)
    toy.write("src/toy/big.py", "".join(f"X{i} = {i}\n" for i in range(700)))
    toy.commit("F001: big")
    assert verify(toy, "F001").returncode == 0
