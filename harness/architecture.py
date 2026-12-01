"""The product's architecture declaration, `config/architecture.toml` (INV-007).

The project owns the file: the template creates it empty and never changes it again
(copier `_skip_if_exists`). The first change of a product declares its architecture there
(the planner writes it on the change branch, the owner approves it at gate 2; `config/**`
is owner-approved configuration in the permission matrix).

    [layers]
    order = ["app", "usecases", "domain"]  # top to bottom; order[0] is the composition root
    adapters = "infra"                     # imported only by order[0]; imports only `pure`
    pure = ["domain"]                      # import only the standard library and themselves
    testing = "testing"                    # test-facing package; nothing else imports it

    [llm]
    enabled = false                        # true activates INV-009, INV-010 and INV-013

Everything that depends on the product's shape reads it from here: the import-linter
contracts (`harness/checks/layers.py`), the architecture tests (`tests/architecture/`),
`check_all.py` and `verify_feature.py` (the LLM steps), `change.py validate`, the context
pack and `doctor.py`. Parameters of the LLM tooling stay in `pyproject.toml`
(`[tool.harness.architecture]` prompts_dir and llm_packages, `[tool.harness.evals]`).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PATH = "config/architecture.toml"
NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
LAYER_KEYS = {"order", "adapters", "pure", "testing"}
LLM_KEYS = {"enabled"}


class DeclarationError(Exception):
    """The declaration file exists but is not valid; `problems` lists every reason."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Declaration:
    order: tuple[str, ...] = ()
    adapters: str = ""
    pure: tuple[str, ...] = ()
    testing: str = "testing"
    llm: bool = False
    exists: bool = True

    @property
    def empty(self) -> bool:
        return not self.order and not self.adapters

    @property
    def composition_root(self) -> str:
        return self.order[0] if self.order else ""

    @property
    def names(self) -> list[str]:
        """Every declared top-level name in `src/<package>/`."""
        return [*self.order, *([self.adapters] if self.adapters else []), self.testing]

    def summary(self) -> list[str]:
        if not self.exists:
            return [f"{PATH} is missing"]
        lines = [
            "layers (top to bottom): "
            + (" > ".join(self.order) if self.order else "none declared"),
            f"adapters: {self.adapters or 'none'}"
            + (f" (imported only by {self.composition_root})" if self.adapters else ""),
            f"pure (standard library only): {', '.join(self.pure) or 'none'}",
            f"test-facing package: {self.testing}",
            "LLM use: "
            + ("declared" if self.llm else "not declared (INV-009, 010, 013 not active)"),
        ]
        return lines


def _string_list(value: Any, key: str, problems: list[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append(f"[layers] {key} must be a list of strings")
        return ()
    return tuple(value)


def parse(text: str) -> Declaration:
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise DeclarationError([f"{PATH} is not valid TOML: {exc}"]) from exc
    problems: list[str] = []
    for key in sorted(set(document) - {"layers", "llm"}):
        problems.append(f"unknown section or key '{key}' (allowed: [layers], [llm])")
    layers = document.get("layers", {})
    llm = document.get("llm", {})
    if not isinstance(layers, dict) or not isinstance(llm, dict):
        raise DeclarationError(["[layers] and [llm] must be tables"])
    for key in sorted(set(layers) - LAYER_KEYS):
        problems.append(f"unknown key [layers] {key} (allowed: {', '.join(sorted(LAYER_KEYS))})")
    for key in sorted(set(llm) - LLM_KEYS):
        problems.append(f"unknown key [llm] {key} (allowed: enabled)")

    order = _string_list(layers.get("order", []), "order", problems)
    pure = _string_list(layers.get("pure", []), "pure", problems)
    adapters = layers.get("adapters", "")
    testing = layers.get("testing", "testing")
    enabled = llm.get("enabled", False)
    if not isinstance(adapters, str):
        problems.append("[layers] adapters must be a string")
        adapters = ""
    if not isinstance(testing, str) or not testing:
        problems.append("[layers] testing must be a non-empty string")
        testing = "testing"
    if not isinstance(enabled, bool):
        problems.append("[llm] enabled must be true or false")
        enabled = False

    for name in [*order, *pure, *([adapters] if adapters else []), testing]:
        if not NAME.match(name):
            problems.append(
                f"'{name}' is not a valid package name (lowercase, digits, underscores)"
            )
    duplicates = sorted({name for name in order if order.count(name) > 1})
    if duplicates:
        problems.append(f"[layers] order lists {', '.join(duplicates)} more than once")
    if adapters and adapters in order:
        problems.append(f"[layers] adapters '{adapters}' must not also be a layer in order")
    if adapters and not order:
        problems.append("[layers] adapters needs a composition root: declare order first")
    if testing in order or testing == adapters:
        problems.append(f"[layers] testing '{testing}' must not also be a layer or the adapters")
    for name in pure:
        if name not in order:
            problems.append(f"[layers] pure lists '{name}', which is not in order")
    if problems:
        raise DeclarationError(problems)
    return Declaration(order, adapters, pure, testing, enabled)


def load(root: Path) -> Declaration:
    """The declaration; a missing file counts as empty with `exists=False`."""
    path = root / PATH
    if not path.exists():
        return Declaration(exists=False)
    return parse(path.read_text(encoding="utf-8"))


def load_or_empty(root: Path) -> tuple[Declaration, list[str]]:
    """(declaration, problems); an invalid file yields an empty declaration and its problems."""
    try:
        decl = load(root)
    except DeclarationError as exc:
        return Declaration(), exc.problems
    return decl, ([] if decl.exists else [f"{PATH} is missing"])


def top_level(package_dir: Path) -> dict[str, str]:
    """Python packages and modules directly in `package_dir`: {name: path relative to it}.

    A folder counts when it contains Python files anywhere below it; `__init__.py` and
    `__pycache__` do not count. Non-Python folders (JSON Schemas) are not layers.
    """
    found: dict[str, str] = {}
    if not package_dir.is_dir():
        return found
    for entry in sorted(package_dir.iterdir()):
        if entry.name == "__pycache__" or entry.name.startswith("."):
            continue
        if entry.is_dir() and any(entry.rglob("*.py")):
            found[entry.name] = entry.name + "/"
        elif entry.is_file() and entry.suffix == ".py" and entry.name != "__init__.py":
            found[entry.stem] = entry.name
    return found


def undeclared(root: Path, src_dir: str, decl: Declaration) -> list[str]:
    """Top-level packages and modules of the product that the declaration does not name."""
    package_dir = root / src_dir
    declared = set(decl.names)
    out: list[str] = []
    for name, rel in top_level(package_dir).items():
        if name not in declared:
            out.append(
                f"{src_dir}/{rel}: '{name}' is not declared in {PATH} [layers] "
                "(order, adapters or testing); declare it before adding it (INV-007)"
            )
    return out


def not_created(root: Path, src_dir: str, decl: Declaration) -> list[str]:
    present = set(top_level(root / src_dir))
    return [name for name in decl.names if name not in present and name != decl.testing]


def contracts(
    decl: Declaration, package: str, present: set[str] | None = None
) -> list[dict[str, Any]]:
    """import-linter contracts derived from the declaration.

    With `present`, layers that do not exist yet are left out (a declared layer is created by
    a later feature); a contract with nothing left to check is dropped.
    """

    def keep(names: list[str]) -> list[str]:
        return [f"{package}.{n}" for n in names if present is None or n in present]

    out: list[dict[str, Any]] = []
    order = list(decl.order)
    layers = keep(order)
    if len(layers) >= 2:
        out.append({"name": f"Layers: {' > '.join(order)}", "type": "layers", "layers": layers})
    if decl.adapters:
        adapters = keep([decl.adapters])
        sources = keep(order[1:])
        if adapters and sources:
            out.append(
                {
                    "name": f"Only {decl.composition_root} imports {decl.adapters}",
                    "type": "forbidden",
                    "source_modules": sources,
                    "forbidden_modules": adapters,
                }
            )
        upward = keep([n for n in order if n not in decl.pure])
        if adapters and upward:
            label = decl.adapters.capitalize()
            out.append(
                {
                    "name": f"{label} depends only on {' and '.join(decl.pure)}"
                    if decl.pure
                    else f"{label} imports no layer",
                    "type": "forbidden",
                    "source_modules": adapters,
                    "forbidden_modules": upward,
                }
            )
    sources = keep([*order, *([decl.adapters] if decl.adapters else [])])
    testing = keep([decl.testing])
    if sources and testing:
        out.append(
            {
                "name": f"Nothing in src imports {package}.{decl.testing}",
                "type": "forbidden",
                "source_modules": sources,
                "forbidden_modules": testing,
            }
        )
    return out


def llm_evidence(root: Path, prompts_dir: str, evals_target: str) -> list[str]:
    """Signs that the product already uses an LLM (for projects updated from harness 1.4)."""
    found: list[str] = []
    folder = root / prompts_dir
    if folder.is_dir() and any(folder.glob("*.md")):
        found.append(f"prompt files in {prompts_dir}")
    if evals_target:
        found.append(f"[tool.harness.evals] target = {evals_target!r}")
    return found


def hints(root: Path, src_dir: str, prompts_dir: str, evals_target: str) -> list[str]:
    """What the owner has to declare, in plain words (adopt.py after an update, doctor.py)."""
    try:
        decl = load(root)
    except DeclarationError as exc:
        return [f"{PATH} is invalid: {problem}" for problem in exc.problems]
    if not decl.exists:
        return [f"{PATH} is missing; `copier update` creates it (docs/harness.md, section 13)"]
    out: list[str] = []
    missing = [n for n in top_level(root / src_dir) if n not in decl.names]
    if missing:
        out.append(
            f"{PATH} does not declare {', '.join(missing)} in {src_dir}/: list the layers top "
            "to bottom in [layers] order, the adapter package in adapters and the "
            "standard-library-only layers in pure (docs/harness.md, section 13)"
        )
    evidence = llm_evidence(root, prompts_dir, evals_target)
    if evidence and not decl.llm:
        out.append(
            f"the product appears to use an LLM ({'; '.join(evidence)}) but {PATH} does not "
            "declare it: set [llm] enabled = true"
        )
    return out
