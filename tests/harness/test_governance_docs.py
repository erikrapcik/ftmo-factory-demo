"""Self-tests that keep the governance documents consistent and parseable."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_DASHES = (chr(0x2014), chr(0x2013))  # em dash, en dash
INPUTS = "docs/inputs/"
TEXT_SUFFIXES = {".md", ".py", ".toml", ".json", ".sh", ".txt", ".yml", ".yaml", ".cfg", ""}


def _repo_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [ROOT / name for name in output.split("\0") if name and (ROOT / name).is_file()]


def test_no_long_dashes_in_repository_text() -> None:
    offenders: list[str] = []
    for path in _repo_files():
        if path.suffix not in TEXT_SUFFIXES or path.name == "uv.lock":
            continue
        if path.relative_to(ROOT).as_posix().startswith(INPUTS):
            continue  # raw input material stays as the owner provided it (change 0005)
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            if any(dash in line for dash in FORBIDDEN_DASHES):
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert not offenders, "Long dashes are not allowed (CLAUDE.md, writing style):\n" + "\n".join(
        offenders
    )


def test_invariants_table_is_complete_and_sequential() -> None:
    rows = [
        line
        for line in (ROOT / "INVARIANTS.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| INV-")
    ]
    ids = [row.split("|")[1].strip() for row in rows]
    assert ids == [f"INV-{number:03d}" for number in range(1, len(ids) + 1)]
    assert len(ids) >= 17
    for row in rows:
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        assert len(cells) == 5, row
        assert all(cells), row


def test_adr_index_matches_adr_files() -> None:
    adr_dir = ROOT / "docs/adr"
    index = (adr_dir / "README.md").read_text(encoding="utf-8")
    files = sorted(adr_dir.glob("[0-9][0-9][0-9][0-9]-*.md"))
    assert files
    for path in files:
        number = path.name[:4]
        status_line = re.search(r"^- Status: (.+)$", path.read_text(encoding="utf-8"), re.M)
        assert status_line, f"{path.name} has no status line"
        row = re.search(
            rf"^\| \[{number}\]\({re.escape(path.name)}\) \| .+ \| (.+) \|$", index, re.M
        )
        assert row, f"{path.name} missing from docs/adr/README.md"
        assert row.group(1).strip() == status_line.group(1).strip(), path.name


def test_claude_md_stays_short() -> None:
    lines = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 120, f"CLAUDE.md has {len(lines)} lines; keep it under about 120"


def test_change_templates_have_required_sections() -> None:
    proposal = (ROOT / "changes/_templates/proposal.md").read_text(encoding="utf-8")
    required = [
        "Why",
        "Outcome",
        "Scope",
        "Out of scope",
        "Behavior examples",
        "Spec impact",
        "Invariants and risks touched",
        "Alternatives considered",
        "Size estimate",
        "Open questions",
    ]
    headings = re.findall(r"^## (.+)$", proposal, re.M)
    assert headings == required


def test_tools_ignore_input_material() -> None:
    """Change 0005: ruff, pyright and pytest skip docs/inputs/; the secret scan does not."""
    import tomllib

    tool = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]
    assert "docs/inputs" in tool["ruff"]["extend-exclude"]
    assert "docs/inputs" in tool["pyright"]["exclude"]
    assert "docs/inputs" in tool["pytest"]["ini_options"]["norecursedirs"]
    # Collect docs/ explicitly: testpaths alone would never reach it, so this exercises norecursedirs.
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "docs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert collected.returncode == 5, collected.stdout  # 5: no tests collected
    assert "docs/inputs" not in collected.stdout
    ruff = subprocess.run(
        [str(Path(sys.executable).parent / "ruff"), "check", "--show-files", "."],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert "docs/inputs" not in ruff
