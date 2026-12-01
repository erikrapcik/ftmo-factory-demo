"""Layer contracts derived from the architecture declaration (INV-007).

Usage:
  layers.py [--print] [--json]

Derives the import-linter contracts from `config/architecture.toml` (see
`harness/architecture.py`) and runs `lint-imports` on them:

  - layers: each layer in `order` imports only layers below it;
  - only the composition root (`order[0]`) imports the adapter package;
  - the adapter package imports only `pure` layers;
  - nothing in src imports the test-facing package.

Declared layers that do not exist yet are left out until a feature creates them. Contracts a
project adds itself under `[[tool.importlinter.contracts]]` in pyproject.toml run as well.
`--print` shows the contracts without running them.

Exit codes: 0 ok (or nothing to check), 1 the declaration is invalid or a contract is broken,
2 usage error.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import architecture
import common


def project_contracts(root: Path) -> list[dict[str, Any]]:
    """Extra contracts the project keeps in pyproject.toml ([tool.importlinter])."""
    path = root / "pyproject.toml"
    if not path.exists():
        return []
    with path.open("rb") as handle:
        tool = tomllib.load(handle).get("tool", {})
    return list(tool.get("importlinter", {}).get("contracts", []))


def all_contracts(root: Path, cfg: common.Config) -> list[dict[str, Any]]:
    decl = architecture.load(root)
    present = set(architecture.top_level(root / str(cfg.get("src_dir"))))
    return architecture.contracts(decl, str(cfg.get("package")), present) + project_contracts(root)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise common.UsageError(f"unsupported value in an import-linter contract: {value!r}")


def config_text(package: str, contracts: list[dict[str, Any]]) -> str:
    lines = [
        "[tool.importlinter]",
        f"root_package = {json.dumps(package)}",
        "include_external_packages = true",
    ]
    for contract in contracts:
        lines += ["", "[[tool.importlinter.contracts]]"]
        lines += [f"{key} = {_toml_value(value)}" for key, value in contract.items()]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="layers.py", description="Layer contracts from config/architecture.toml (INV-007)."
    )
    parser.add_argument("--print", action="store_true", help="show the contracts, do not run")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    cfg = common.load_config(root)
    try:
        contracts = all_contracts(root, cfg)
    except architecture.DeclarationError as exc:
        for problem in exc.problems:
            print(f"error: {architecture.PATH}: {problem}")
        return common.EXIT_FAILED
    if args.json or args.print:
        if args.json:
            common.emit_json(contracts)
        else:
            print(config_text(str(cfg.get("package")), contracts), end="")
        return common.EXIT_OK
    if not contracts:
        print(f"layers: no layers declared in {architecture.PATH} yet; no contracts to check")
        return common.EXIT_OK
    lint = Path(sys.executable).parent / "lint-imports"
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "importlinter.toml"
        config.write_text(config_text(str(cfg.get("package")), contracts), encoding="utf-8")
        proc = subprocess.run(
            [str(lint), "--config", str(config), "--no-cache"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    print((proc.stdout + proc.stderr).strip())
    return common.EXIT_OK if proc.returncode == 0 else common.EXIT_FAILED


if __name__ == "__main__":
    sys.exit(common.run_main(main))
