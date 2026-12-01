"""Architecture rules that import-linter cannot express, as reusable functions.

Every rule takes the repository root and returns a list of violations
("<path>:<line>: <message> (<invariant>)"). tests/architecture/ applies them to this
repository; tests/harness/test_architecture_rules.py proves each one fails on a planted
violation (H21). The product's shape (layers, adapters, pure layers, test-facing package, LLM
use) comes from config/architecture.toml through harness/architecture.py; package names,
paths and rule parameters come from [tool.harness] in pyproject.toml.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _architecture() -> Any:
    """harness/architecture.py, the single reader of config/architecture.toml (loaded by path,
    so the folder tests/architecture/ can never shadow it)."""
    import importlib.util

    name = "harness_architecture"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[2] / "harness/architecture.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


@dataclass(frozen=True)
class Settings:
    root: Path
    package: str
    src_dir: Path
    clock_modules: tuple[str, ...]
    random_modules: tuple[str, ...]
    adapter_package: str | None
    prompts_dir: Path
    llm_packages: tuple[str, ...]
    declaration: Any = None
    declaration_problems: tuple[str, ...] = ()
    copy_modules: tuple[str, ...] = ()
    copy_letters: str = ""
    max_module_lines: int = 300
    module_size_exceptions: tuple[tuple[str, str], ...] = ()
    schemas_dir: Path | None = None


def load_settings(root: Path) -> Settings:
    with (root / "pyproject.toml").open("rb") as handle:
        document = tomllib.load(handle)
    harness = document.get("tool", {}).get("harness", {})
    arch = harness.get("architecture", {})
    package = (
        harness.get("package")
        or re.sub(r"[^A-Za-z0-9_]", "_", str(document.get("project", {}).get("name", ""))).lower()
    )
    decl, problems = _architecture().load_or_empty(root)
    adapters = f"{package}.{decl.adapters}" if decl.adapters else None
    return Settings(
        root=root,
        package=package,
        src_dir=root / harness.get("src_dir", f"src/{package}"),
        clock_modules=tuple(arch.get("clock_modules", [f"{adapters}.clock"] if adapters else [])),
        random_modules=tuple(
            arch.get("random_modules", [f"{adapters}.random_source"] if adapters else [])
        ),
        adapter_package=adapters,
        prompts_dir=root / arch.get("prompts_dir", f"src/{package}/agent/prompts"),
        llm_packages=tuple(arch.get("llm_packages", ["anthropic", "openai"])),
        copy_modules=tuple(arch.get("copy_modules", [])),
        copy_letters=str(arch.get("copy_letters", "")),
        max_module_lines=int(arch.get("max_module_lines", 300)),
        module_size_exceptions=tuple(sorted(arch.get("module_size_exceptions", {}).items())),
        schemas_dir=root / arch.get("schemas_dir", f"src/{package}/schemas"),
        declaration=decl,
        declaration_problems=tuple(problems),
    )


def module_name(settings: Settings, path: Path) -> str:
    rel = path.relative_to(settings.src_dir.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def repository_files(root: Path, folder: Path) -> list[Path]:
    """Files under `folder` that git does not ignore (all files when root is not a git repository).

    OS artifacts such as .DS_Store are gitignored and never count as repository content.
    """
    import subprocess

    rel = folder.relative_to(root).as_posix()
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", rel],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return sorted(
            root / name for name in result.stdout.split("\0") if name and (root / name).is_file()
        )
    return sorted(path for path in folder.rglob("*") if path.is_file())


def source_files(settings: Settings) -> Iterator[tuple[Path, str, ast.Module]]:
    for path in sorted(settings.src_dir.rglob("*.py")):
        yield path, module_name(settings, path), ast.parse(path.read_text(encoding="utf-8"))


def in_package(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


def imports(tree: ast.Module) -> Iterator[tuple[int, str, list[str]]]:
    """(line, imported module, imported names) for every import statement."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, []
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module, [alias.name for alias in node.names]


def where(settings: Settings, path: Path, line: int) -> str:
    return f"{path.relative_to(settings.root).as_posix()}:{line}"


CLOCK_CALLS = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("date", "today"),
    ("time", "time"),
    ("time", "time_ns"),
    ("time", "localtime"),
    ("time", "gmtime"),
}
RANDOM_MODULES = {"random", "secrets"}
RANDOM_CALLS = {("uuid", "uuid1"), ("uuid", "uuid4"), ("os", "urandom")}


def _attribute_pair(node: ast.AST) -> tuple[str, str] | None:
    if isinstance(node, ast.Attribute):
        base = node.value
        if isinstance(base, ast.Name):
            return base.id, node.attr
        if isinstance(base, ast.Attribute):
            return base.attr, node.attr
    return None


def clock_and_randomness(root: Path) -> list[str]:
    """INV-008: time and randomness only through the Clock port and an injected source."""
    settings = load_settings(root)
    violations: list[str] = []
    for path, module, tree in source_files(settings):
        clock_ok = module in settings.clock_modules
        random_ok = module in settings.random_modules
        for line, imported, names in imports(tree):
            top = imported.split(".")[0]
            if top in RANDOM_MODULES and not random_ok:
                violations.append(f"{where(settings, path, line)}: imports {imported} (INV-008)")
            for name in names:
                if (imported, name) in CLOCK_CALLS and not clock_ok:
                    violations.append(
                        f"{where(settings, path, line)}: imports {imported}.{name} (INV-008)"
                    )
                if (imported, name) in RANDOM_CALLS and not random_ok:
                    violations.append(
                        f"{where(settings, path, line)}: imports {imported}.{name} (INV-008)"
                    )
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                pair = _attribute_pair(node.func)
                if pair in CLOCK_CALLS and not clock_ok:
                    violations.append(
                        f"{where(settings, path, node.lineno)}: calls {pair[0]}.{pair[1]}() (INV-008)"
                    )
                if pair in RANDOM_CALLS and not random_ok:
                    violations.append(
                        f"{where(settings, path, node.lineno)}: calls {pair[0]}.{pair[1]}() (INV-008)"
                    )
    return violations


IO_MODULES = {
    "subprocess",
    "socket",
    "urllib",
    "http",
    "ssl",
    "ftplib",
    "smtplib",
    "imaplib",
    "poplib",
    "telnetlib",
    "requests",
    "httpx",
    "aiohttp",
    "websockets",
    "asyncio.subprocess",
}


def declaration_is_valid(root: Path) -> list[str]:
    """INV-007: config/architecture.toml exists and is a valid declaration."""
    settings = load_settings(root)
    return [
        f"{_architecture().PATH}: {problem} (INV-007)" for problem in settings.declaration_problems
    ]


def every_package_is_declared(root: Path) -> list[str]:
    """INV-007: every package and module in src/<package>/ is declared in config/architecture.toml.

    import-linter checks only the packages its contracts name; an undeclared package would
    escape every contract. An empty declaration with an empty package passes, so the first
    change that adds a package must declare the architecture.
    """
    settings = load_settings(root)
    rel = settings.src_dir.relative_to(root).as_posix()
    return _architecture().undeclared(root, rel, settings.declaration)


def io_only_in_adapters(root: Path) -> list[str]:
    """INV-007, INV-012: processes and network only in the declared adapter package."""
    settings = load_settings(root)
    where_ok = settings.adapter_package or "an adapter package (none declared)"
    violations: list[str] = []
    for path, module, tree in source_files(settings):
        if settings.adapter_package and in_package(module, settings.adapter_package):
            continue
        for line, imported, _ in imports(tree):
            if imported in IO_MODULES or imported.split(".")[0] in IO_MODULES:
                violations.append(
                    f"{where(settings, path, line)}: imports {imported} outside {where_ok} (INV-007)"
                )
    return violations


def llm_sdks_only_in_adapters(root: Path) -> list[str]:
    """INV-009: LLM SDKs only in adapters; everything else uses the ModelRunner port.

    Without declared LLM use (INV-009 not active) any LLM SDK import fails: the architecture
    declaration has to say that the product uses an LLM before it does.
    """
    settings = load_settings(root)
    llm = bool(settings.declaration.llm)
    violations: list[str] = []
    for path, module, tree in source_files(settings):
        if llm and settings.adapter_package and in_package(module, settings.adapter_package):
            continue
        for line, imported, _ in imports(tree):
            if not any(in_package(imported, sdk) for sdk in settings.llm_packages):
                continue
            if llm:
                message = f"imports LLM SDK {imported}; use the ModelRunner port (INV-009)"
            else:
                message = (
                    f"imports LLM SDK {imported}, but {_architecture().PATH} declares no LLM use "
                    "([llm] enabled = true activates INV-009, 010, 013) (INV-007)"
                )
            violations.append(f"{where(settings, path, line)}: {message}")
    return violations


def pure_layers_are_stdlib_only(root: Path) -> list[str]:
    """INV-007: the declared pure layers import only the standard library and themselves."""
    settings = load_settings(root)
    violations: list[str] = []
    for name in settings.declaration.pure:
        layer = f"{settings.package}.{name}"
        for path, module, tree in source_files(settings):
            if not in_package(module, layer):
                continue
            for line, imported, _ in imports(tree):
                top = imported.split(".")[0]
                if (
                    in_package(imported, layer)
                    or top in sys.stdlib_module_names
                    or top == "__future__"
                ):
                    continue
                violations.append(
                    f"{where(settings, path, line)}: pure layer {name} imports {imported} (INV-007)"
                )
    return violations


def package_contents(root: Path) -> list[str]:
    """Package contents: Python code, `py.typed`, JSON Schemas in `schemas_dir` and, once LLM
    use is declared, prompt files in `prompts_dir`. Nothing else lives in the package."""
    settings = load_settings(root)
    llm = bool(settings.declaration.llm)
    allowed = "JSON Schemas in " + (
        settings.schemas_dir.relative_to(root).as_posix() if settings.schemas_dir else "-"
    )
    if llm:
        allowed += f" and prompts in {settings.prompts_dir.relative_to(root).as_posix()}"
    violations: list[str] = []
    for path in repository_files(settings.root, settings.src_dir):
        if (
            path.suffix == ".py"
            or path.name in ("py.typed", ".gitkeep")
            or "__pycache__" in path.parts
        ):
            continue
        if (
            path.suffix == ".json"
            and settings.schemas_dir is not None
            and settings.schemas_dir in path.parents
        ):
            continue
        if llm and settings.prompts_dir in path.parents:
            continue
        violations.append(
            f"{where(settings, path, 1)}: non-code file; only {allowed} (package contents)"
        )
    return violations


def prompts_have_versioned_front_matter(root: Path) -> list[str]:
    """INV-013 (active once LLM use is declared): every prompt file carries versioned front
    matter. Without declared LLM use there are no prompts (package_contents rejects them)."""
    settings = load_settings(root)
    violations: list[str] = []
    if not settings.declaration.llm:
        return violations
    for path in repository_files(settings.root, settings.src_dir):
        if settings.prompts_dir not in path.parents:
            continue
        if path.suffix != ".md":
            if path.name != ".gitkeep":
                violations.append(
                    f"{where(settings, path, 1)}: only Markdown prompts belong in "
                    f"{settings.prompts_dir.relative_to(root).as_posix()} (INV-013)"
                )
            continue
        head = path.read_text(encoding="utf-8").split("---")
        front = head[1] if len(head) >= 3 else ""
        for key in ("name", "version", "inputs", "output_schema"):
            if not re.search(rf"(?m)^{key}:", front):
                violations.append(
                    f"{where(settings, path, 1)}: prompt front matter lacks '{key}' (INV-013)"
                )
    return violations


def _interfaces(root: Path) -> dict[str, list[str]]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness"))
    try:
        import common  # type: ignore[import-not-found]

        return dict(common.load_specs(root).interfaces)
    finally:
        sys.path.pop(0)


def acceptance_tests_use_public_interface(root: Path) -> list[str]:
    """Specs convention: acceptance tests import only the area's test-facing interface."""
    settings = load_settings(root)
    interfaces = _interfaces(root)
    testing = f"{settings.package}.testing"
    violations: list[str] = []
    base = root / "tests/acceptance"
    for path in sorted(base.rglob("*.py")) if base.exists() else []:
        area = (
            path.relative_to(base).parts[0].upper() if len(path.relative_to(base).parts) > 1 else ""
        )
        allowed = interfaces.get(area, [])
        modules = {entry.split(" ")[0] for entry in allowed}
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, imported, names in imports(tree):
            top = imported.split(".")[0]
            if top in sys.stdlib_module_names or top in ("pytest", "__future__"):
                continue
            if in_package(imported, testing) or imported in modules:
                continue
            if names and all(f"{imported}.{name}" in modules for name in names):
                continue
            violations.append(
                f"{path.relative_to(root).as_posix()}:{line}: imports {imported}"
                f"{' (' + ', '.join(names) + ')' if names else ''}, not in the test-facing interface of area {area or '?'}"
            )
    return violations


def _docstring_nodes(tree: ast.Module) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def no_copy_literals_outside_copy(root: Path) -> list[str]:
    """Copy catalogue: user-facing text lives in configuration, not in code.

    Heuristic: a string constant (not a docstring) containing one of the characters in
    `copy_letters` (for example the letters with diacritics of the product's language), in a
    module outside `copy_modules`. Text without those letters is not detected. An empty
    `copy_letters` turns the rule off.
    """
    settings = load_settings(root)
    violations: list[str] = []
    if not settings.copy_letters:
        return violations
    letters = re.compile(f"[{re.escape(settings.copy_letters)}]", re.IGNORECASE)
    for path, module, tree in source_files(settings):
        if any(in_package(module, allowed) for allowed in settings.copy_modules):
            continue
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and letters.search(node.value)
            ):
                violations.append(
                    f"{where(settings, path, node.lineno)}: user-facing text {node.value[:30]!r} belongs "
                    "in the copy catalogue (copy catalogue)"
                )
    return violations


def module_size_limit(root: Path) -> list[str]:
    """Small modules: no module over `max_module_lines` lines unless listed with a reason."""
    settings = load_settings(root)
    exceptions = dict(settings.module_size_exceptions)
    violations: list[str] = []
    for path, module, _ in source_files(settings):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        if lines > settings.max_module_lines and module not in exceptions:
            violations.append(
                f"{where(settings, path, 1)}: {lines} lines, limit {settings.max_module_lines}; split "
                "it or list it in module_size_exceptions with an ADR (module size)"
            )
    return violations
