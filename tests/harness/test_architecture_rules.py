"""H21: each architecture rule fails on a planted violation and passes on a clean package.

The product's shape comes from config/architecture.toml (harness 2.0.0); the default package
here uses the most layered declaration (scheduler and LLM layer, as the first product), and
dedicated tests cover an empty declaration and a declaration without LLM use.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "architecture"))
import rules

PYPROJECT = """\
[tool.harness]
package = "pkg"
src_dir = "src/pkg"

[tool.harness.architecture]
prompts_dir = "src/pkg/agent/prompts"
llm_packages = ["anthropic", "openai"]
copy_modules = ["pkg.infra.copy_loader"]
copy_letters = "\u00e1\u00e4\u010d\u010f\u00e9\u00ed\u013a\u013e\u0148\u00f3\u00f4\u0155\u0161\u0165\u00fa\u00fd\u017e"
max_module_lines = 20
module_size_exceptions = { "pkg.infra.big" = "ADR 0099" }
schemas_dir = "src/pkg/schemas"
"""

SPEC = """\
---
area: CORE
title: Core
status: active
last_change: 0001-x
---

## Test-facing interface
- `pkg.testing` (all public names)
- `pkg.app.cli.main`

### REQ-CORE-001: X
The system SHALL x.

#### Scenario: x
- GIVEN a
- WHEN b
- THEN c
"""


LAYERED = """\
[layers]
order = ["app", "scheduler", "agent", "usecases", "domain"]
adapters = "infra"
pure = ["domain"]
testing = "testing"

[llm]
enabled = true
"""

NO_LLM = """\
[layers]
order = ["app", "usecases", "domain"]
adapters = "infra"
pure = ["domain"]
"""

EMPTY = '[layers]\norder = []\nadapters = ""\npure = []\ntesting = "testing"\n\n[llm]\nenabled = false\n'


def declare(root: Path, text: str) -> None:
    (root / "config").mkdir(exist_ok=True)
    (root / "config/architecture.toml").write_text(text, encoding="utf-8")


def make_package(root: Path, declaration: str = LAYERED) -> Path:
    (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    declare(root, declaration)
    packages = ["", "app", "usecases", "domain", "infra", "testing"]
    if "scheduler" in declaration:
        packages += ["scheduler", "agent", "agent/prompts"]
    for package in packages:
        folder = root / "src/pkg" / package
        folder.mkdir(parents=True, exist_ok=True)
        if package != "agent/prompts":
            (folder / "__init__.py").write_text("", encoding="utf-8")
    (root / "src/pkg/app/cli.py").write_text("def main() -> int:\n    return 0\n", encoding="utf-8")
    (root / "specs").mkdir()
    (root / "specs/core.md").write_text(SPEC, encoding="utf-8")
    (root / "tests/acceptance/core").mkdir(parents=True)
    (root / "tests/acceptance/core/test_ok.py").write_text(
        "import json\nimport pytest\nfrom pkg.testing import helper\nfrom pkg.app.cli import main\n",
        encoding="utf-8",
    )
    return root


Rule = Callable[[Path], list[str]]

DECLARATION_RULES: set[Rule] = {rules.declaration_is_valid, rules.every_package_is_declared}

PLANTED: list[tuple[str, Rule, str, str, str]] = [
    (
        "clock call",
        rules.clock_and_randomness,
        "src/pkg/domain/model.py",
        "import datetime\nX = datetime.datetime.now()\n",
        "INV-008",
    ),
    (
        "clock import",
        rules.clock_and_randomness,
        "src/pkg/usecases/run.py",
        "from time import time\n",
        "INV-008",
    ),
    (
        "random import",
        rules.clock_and_randomness,
        "src/pkg/usecases/pick.py",
        "import random\n",
        "INV-008",
    ),
    (
        "uuid4",
        rules.clock_and_randomness,
        "src/pkg/agent/ids.py",
        "import uuid\nX = uuid.uuid4()\n",
        "INV-008",
    ),
    (
        "subprocess",
        rules.io_only_in_adapters,
        "src/pkg/usecases/shell.py",
        "import subprocess\n",
        "INV-007",
    ),
    (
        "urllib",
        rules.io_only_in_adapters,
        "src/pkg/agent/fetch.py",
        "from urllib.request import urlopen\n",
        "INV-007",
    ),
    ("httpx", rules.io_only_in_adapters, "src/pkg/app/web.py", "import httpx\n", "INV-007"),
    (
        "llm sdk",
        rules.llm_sdks_only_in_adapters,
        "src/pkg/agent/llm.py",
        "import anthropic\n",
        "INV-009",
    ),
    (
        "third party in domain",
        rules.pure_layers_are_stdlib_only,
        "src/pkg/domain/x.py",
        "import pydantic\n",
        "INV-007",
    ),
    (
        "domain imports usecases",
        rules.pure_layers_are_stdlib_only,
        "src/pkg/domain/y.py",
        "from pkg.usecases import run\n",
        "INV-007",
    ),
    (
        "prompt outside dir",
        rules.package_contents,
        "src/pkg/usecases/coach.md",
        "hello\n",
        "package contents",
    ),
    (
        "prompt without version",
        rules.prompts_have_versioned_front_matter,
        "src/pkg/agent/prompts/coach.md",
        "---\nname: coach\ninputs: []\noutput_schema: x\n---\nhi\n",
        "INV-013",
    ),
    (
        "copy literal",
        rules.no_copy_literals_outside_copy,
        "src/pkg/usecases/morning.py",
        'TEXT = "Dobr\u00e9 r\u00e1no"\n',
        "copy catalogue",
    ),
    (
        "copy literal in f-string",
        rules.no_copy_literals_outside_copy,
        "src/pkg/agent/reply.py",
        'def f(n: int) -> str:\n    return f"{n} \u00falohy"\n',
        "copy catalogue",
    ),
    (
        "module too long",
        rules.module_size_limit,
        "src/pkg/usecases/long.py",
        "X = 1\n" * 21,
        "module size",
    ),
    (
        "json outside schemas dir",
        rules.package_contents,
        "src/pkg/domain/event.json",
        "{}\n",
        "package contents",
    ),
    (
        "capital copy letter",
        rules.no_copy_literals_outside_copy,
        "src/pkg/usecases/title.py",
        'TEXT = "\u00daloha"\n',
        "copy catalogue",
    ),
    (
        "copy literal after a docstring",
        rules.no_copy_literals_outside_copy,
        "src/pkg/usecases/second.py",
        '"""Module."""\n\n\ndef f() -> str:\n    """Fn."""\n    return "\u010d"\n',
        "copy catalogue",
    ),
    (
        "non-json file in schemas dir",
        rules.package_contents,
        "src/pkg/schemas/notes.md",
        "notes\n",
        "package contents",
    ),
    (
        "json in package root",
        rules.package_contents,
        "src/pkg/event.json",
        "{}\n",
        "package contents",
    ),
    (
        "acceptance imports internals",
        rules.acceptance_tests_use_public_interface,
        "tests/acceptance/core/test_bad.py",
        "from pkg.domain import model\n",
        "test-facing interface",
    ),
]


def test_clean_package_has_no_violations(tmp_path: Path) -> None:
    root = make_package(tmp_path)
    (root / "src/pkg/infra/clock.py").write_text(
        "import datetime\nX = datetime.datetime.now()\n", encoding="utf-8"
    )
    (root / "src/pkg/infra/random_source.py").write_text("import random\n", encoding="utf-8")
    (root / "src/pkg/infra/net.py").write_text(
        "import subprocess\nimport anthropic\n", encoding="utf-8"
    )
    (root / "src/pkg/agent/prompts/coach.md").write_text(
        "---\nname: coach\nversion: 1.0.0\ninputs: [message]\noutput_schema: reply\n---\nhi\n",
        encoding="utf-8",
    )
    (root / "src/pkg/infra/copy_loader.py").write_text(
        'X = "Dobr\u00e9 r\u00e1no"\n', encoding="utf-8"
    )
    (root / "src/pkg/infra/big.py").write_text("X = 1\n" * 40, encoding="utf-8")
    (root / "src/pkg/domain/doc.py").write_text(
        '"""\u00dalohy a z\u00e1v\u00e4zky."""\n', encoding="utf-8"
    )
    (root / "src/pkg/domain/docs2.py").write_text(
        'class A:\n    """\u00dalohy."""\n\n    def f(self) -> None:\n        """Z\u00e1v\u00e4zky."""\n',
        encoding="utf-8",
    )
    (root / "src/pkg/usecases/exact.py").write_text("X = 1\n" * 20, encoding="utf-8")
    (root / "src/pkg/schemas").mkdir()
    (root / "src/pkg/schemas/event.schema.json").write_text("{}\n", encoding="utf-8")
    for rule in {r for _, r, _, _, _ in PLANTED} | DECLARATION_RULES:
        assert rule(root) == [], rule.__name__


@pytest.mark.parametrize(
    ("label", "rule", "rel", "code", "marker"), PLANTED, ids=[p[0] for p in PLANTED]
)
def test_h21_rule_fails_on_planted_violation(
    tmp_path: Path, label: str, rule: Rule, rel: str, code: str, marker: str
) -> None:
    root = make_package(tmp_path)
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code, encoding="utf-8")
    violations = rule(root)
    assert violations, label
    assert any(rel in v and marker in v for v in violations), violations


def test_empty_declaration_with_an_empty_package_passes_every_rule(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    declare(tmp_path, EMPTY)
    for package in ("", "testing"):
        (tmp_path / "src/pkg" / package).mkdir(parents=True, exist_ok=True)
        (tmp_path / "src/pkg" / package / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src/pkg/py.typed").write_text("", encoding="utf-8")
    all_rules = {r for _, r, _, _, _ in PLANTED} | DECLARATION_RULES
    for rule in all_rules:
        assert rule(tmp_path) == [], rule.__name__


@pytest.mark.parametrize("planted", ["app/__init__.py", "jobs/__init__.py", "helpers.py"])
def test_inv007_first_undeclared_package_fails(tmp_path: Path, planted: str) -> None:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    declare(tmp_path, EMPTY)
    target = tmp_path / "src/pkg" / planted
    target.parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "src/pkg/__init__.py").write_text("", encoding="utf-8")
    target.write_text("X = 1\n", encoding="utf-8")
    violations = rules.every_package_is_declared(tmp_path)
    name = planted.split("/")[0].removesuffix(".py")
    assert len(violations) == 1 and f"'{name}' is not declared" in violations[0], violations
    assert "INV-007" in violations[0]


def test_inv007_undeclared_package_next_to_declared_layers_fails(tmp_path: Path) -> None:
    root = make_package(tmp_path, NO_LLM)
    (root / "src/pkg/scheduler").mkdir()
    (root / "src/pkg/scheduler/__init__.py").write_text("", encoding="utf-8")
    assert rules.every_package_is_declared(root) == [
        "src/pkg/scheduler/: 'scheduler' is not declared in config/architecture.toml [layers] "
        "(order, adapters or testing); declare it before adding it (INV-007)"
    ]
    (root / "src/pkg/schemas").mkdir()
    (root / "src/pkg/schemas/event.schema.json").write_text("{}\n", encoding="utf-8")
    assert len(rules.every_package_is_declared(root)) == 1  # a folder without Python is no layer


def test_invalid_declaration_is_reported(tmp_path: Path) -> None:
    root = make_package(tmp_path, NO_LLM)
    declare(
        root, '[layers]\norder = ["app", "app"]\npure = ["domain"]\nadapters = "app"\nextra = 1\n'
    )
    problems = "\n".join(rules.declaration_is_valid(root))
    for expected in (
        "unknown key [layers] extra",
        "lists app more than once",
        "adapters 'app' must not also be a layer",
        "pure lists 'domain', which is not in order",
    ):
        assert expected in problems, problems
    (root / "config/architecture.toml").unlink()
    assert rules.declaration_is_valid(root) == [
        "config/architecture.toml: config/architecture.toml is missing (INV-007)"
    ]


def test_without_declared_llm_use_llm_rules_are_not_active_but_sdks_fail(tmp_path: Path) -> None:
    root = make_package(tmp_path, NO_LLM)
    (root / "src/pkg/infra/model.py").write_text("import anthropic\n", encoding="utf-8")
    violations = rules.llm_sdks_only_in_adapters(root)
    assert len(violations) == 1 and "declares no LLM use" in violations[0], violations
    prompts = root / "src/pkg/agent/prompts"
    prompts.mkdir(parents=True)
    (prompts / "coach.md").write_text("no front matter\n", encoding="utf-8")
    assert rules.prompts_have_versioned_front_matter(root) == []  # INV-013 not active
    assert any("coach.md" in v and "package contents" in v for v in rules.package_contents(root))
    declare(root, NO_LLM + "\n[llm]\nenabled = true\n")
    assert rules.llm_sdks_only_in_adapters(root) == []
    assert rules.package_contents(root) == []
    assert any("lacks 'version'" in v for v in rules.prompts_have_versioned_front_matter(root))


def test_pure_layers_and_adapters_follow_the_declaration(tmp_path: Path) -> None:
    root = make_package(tmp_path, NO_LLM.replace('adapters = "infra"', 'adapters = ""'))
    (root / "src/pkg/infra/__init__.py").unlink()
    (root / "src/pkg/infra").rmdir()
    (root / "src/pkg/usecases/shell.py").write_text("import subprocess\n", encoding="utf-8")
    violations = rules.io_only_in_adapters(root)
    assert violations and "none declared" in violations[0]
    declare(root, NO_LLM.replace('pure = ["domain"]', 'pure = ["domain", "usecases"]'))
    (root / "src/pkg/infra").mkdir()
    (root / "src/pkg/infra/__init__.py").write_text("", encoding="utf-8")
    assert rules.pure_layers_are_stdlib_only(root) == []
    (root / "src/pkg/usecases/third.py").write_text("import yaml\n", encoding="utf-8")
    assert any(
        "pure layer usecases imports yaml" in v for v in rules.pure_layers_are_stdlib_only(root)
    )


# Contracts the template shipped in pyproject.toml up to 1.4.0, for package `pkg`.
CONTRACTS_1_4 = [
    {
        "name": "Layers: app > scheduler > agent > usecases > domain",
        "type": "layers",
        "layers": ["pkg.app", "pkg.scheduler", "pkg.agent", "pkg.usecases", "pkg.domain"],
    },
    {
        "name": "Only app imports infra",
        "type": "forbidden",
        "source_modules": ["pkg.scheduler", "pkg.agent", "pkg.usecases", "pkg.domain"],
        "forbidden_modules": ["pkg.infra"],
    },
    {
        "name": "Infra depends only on domain",
        "type": "forbidden",
        "source_modules": ["pkg.infra"],
        "forbidden_modules": ["pkg.app", "pkg.scheduler", "pkg.agent", "pkg.usecases"],
    },
    {
        "name": "Nothing in src imports pkg.testing",
        "type": "forbidden",
        "source_modules": [
            "pkg.app",
            "pkg.scheduler",
            "pkg.agent",
            "pkg.usecases",
            "pkg.domain",
            "pkg.infra",
        ],
        "forbidden_modules": ["pkg.testing"],
    },
]


def _architecture() -> Any:
    return rules._architecture()


def test_layered_declaration_gives_exactly_the_contracts_of_1_4() -> None:
    arch = _architecture()
    assert arch.contracts(arch.parse(LAYERED), "pkg") == CONTRACTS_1_4


def test_contracts_of_other_shapes() -> None:
    arch = _architecture()
    assert arch.contracts(arch.parse(EMPTY), "pkg") == []
    no_llm = arch.contracts(arch.parse(NO_LLM), "pkg")
    assert [c["name"] for c in no_llm] == [
        "Layers: app > usecases > domain",
        "Only app imports infra",
        "Infra depends only on domain",
        "Nothing in src imports pkg.testing",
    ]
    # A declared layer that does not exist yet is left out until a feature creates it.
    partial = arch.contracts(arch.parse(NO_LLM), "pkg", present={"app", "domain", "testing"})
    assert partial[0]["layers"] == ["pkg.app", "pkg.domain"]
    assert [c["name"] for c in partial] == [
        "Layers: app > usecases > domain",
        "Nothing in src imports pkg.testing",
    ]


def _lint_project(tmp_path: Path, declaration: str) -> Path:
    root = make_package(tmp_path, declaration)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "0"\n\n' + PYPROJECT, encoding="utf-8"
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _layers(root: Path) -> subprocess.CompletedProcess[str]:
    from envtools import clean_env

    script = Path(__file__).resolve().parents[2] / "harness/checks/layers.py"
    return subprocess.run(
        [sys.executable, str(script)],
        cwd=root,
        env=clean_env(PYTHONPATH=str(root / "src")),
        capture_output=True,
        text=True,
        check=False,
    )


VIOLATIONS_NO_LLM = [
    ("domain/up.py", "import pkg.app\n", "Layers: app > usecases > domain"),
    ("usecases/io.py", "import pkg.infra\n", "Only app imports infra"),
    ("infra/back.py", "import pkg.usecases\n", "Infra depends only on domain"),
    ("app/fake.py", "import pkg.testing\n", "Nothing in src imports pkg.testing"),
]
VIOLATIONS_LAYERED = [
    ("agent/up.py", "import pkg.scheduler\n", "Layers: app > scheduler > agent"),
    ("scheduler/io.py", "import pkg.infra\n", "Only app imports infra"),
    ("infra/back.py", "import pkg.agent\n", "Infra depends only on domain"),
]


@pytest.mark.parametrize(
    ("declaration", "violations"),
    [(NO_LLM, VIOLATIONS_NO_LLM), (LAYERED, VIOLATIONS_LAYERED)],
    ids=["no-llm", "layered-llm"],
)
def test_h21_derived_contracts_fail_on_planted_violation(
    tmp_path: Path, declaration: str, violations: list[tuple[str, str, str]]
) -> None:
    root = _lint_project(tmp_path, declaration)
    clean = _layers(root)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    for rel, code, contract in violations:
        planted = root / "src/pkg" / rel
        planted.write_text(code, encoding="utf-8")
        broken = _layers(root)
        assert broken.returncode == 1, (rel, broken.stdout)
        assert contract in broken.stdout and "BROKEN" in broken.stdout, broken.stdout
        planted.unlink()


def test_layers_script_with_empty_declaration_has_nothing_to_check(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    declare(tmp_path, EMPTY)
    (tmp_path / "src/pkg/testing").mkdir(parents=True)
    (tmp_path / "src/pkg/__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src/pkg/testing/__init__.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    result = _layers(tmp_path)
    assert result.returncode == 0 and "no contracts to check" in result.stdout
    declare(tmp_path, '[layers]\norder = ["a", "a"]\n')
    assert _layers(tmp_path).returncode == 1


def test_project_contracts_in_pyproject_run_with_the_derived_ones(tmp_path: Path) -> None:
    root = _lint_project(tmp_path, NO_LLM)
    with (root / "pyproject.toml").open("a", encoding="utf-8") as handle:
        handle.write(
            '\n[tool.importlinter]\nroot_package = "pkg"\n\n[[tool.importlinter.contracts]]\n'
            'name = "Usecases never import json"\ntype = "forbidden"\n'
            'source_modules = ["pkg.usecases"]\nforbidden_modules = ["json"]\n'
        )
    assert _layers(root).returncode == 0
    (root / "src/pkg/usecases/j.py").write_text("import json\n", encoding="utf-8")
    broken = _layers(root)
    assert broken.returncode == 1 and "Usecases never import json" in broken.stdout


def test_gitignored_os_files_are_not_package_contents(tmp_path: Path) -> None:
    root = make_package(tmp_path)
    (root / ".gitignore").write_text(".DS_Store\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "src/pkg/.DS_Store").write_bytes(b"\0\1")
    assert rules.package_contents(root) == []
    (root / "src/pkg/notes.txt").write_text("x\n", encoding="utf-8")
    assert any("notes.txt" in v for v in rules.package_contents(root))
