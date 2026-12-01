"""Regenerate generated blocks in documentation from harness data.

Usage:
  gen_docs.py --check     exit 1 if docs/harness.md is out of date
  gen_docs.py --write     owner only: rewrite the generated blocks

Generated blocks are delimited by
  <!-- BEGIN GENERATED: <name> --> ... <!-- END GENERATED: <name> -->
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common

DOC = "docs/harness.md"
BLOCKS: dict[str, Callable[[], str]] = {"permission-matrix": common.render_permission_table}


def render(text: str) -> str:
    for name, producer in BLOCKS.items():
        pattern = re.compile(
            rf"(<!-- BEGIN GENERATED: {re.escape(name)} -->\n)(.*?)(<!-- END GENERATED: {re.escape(name)} -->)",
            re.S,
        )
        if not pattern.search(text):
            raise common.HarnessError(f"{DOC} has no generated block {name!r}")
        text = pattern.sub(lambda m, p=producer: m.group(1) + p() + "\n" + m.group(3), text)
    return text


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gen_docs.py", description="Regenerate generated blocks in documentation."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    path = common.find_root() / DOC
    current = path.read_text(encoding="utf-8")
    expected = render(current)
    if args.check:
        if current != expected:
            print(f"{DOC} is out of date; the owner runs harness/gen_docs.py --write")
            return common.EXIT_FAILED
        print(f"{DOC}: generated blocks up to date")
        return common.EXIT_OK
    common.require_owner("gen_docs.py --write")
    path.write_text(expected, encoding="utf-8")
    print(f"{DOC}: generated blocks rewritten")
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
