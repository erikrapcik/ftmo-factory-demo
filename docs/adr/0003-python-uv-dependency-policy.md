# 0003. Python 3.12 with uv; dependency policy

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

The product runs on a Linux VPS; development happens on macOS. The macOS system Python is 3.9, too old for `tomllib`. Coding agents add dependencies freely unless stopped, and each dependency is lasting cost and attack surface. Harness scripts and hooks must start fast and must not break when product dependencies change.

## Decision

- Product and harness use **Python 3.12**, installed through **uv** (`uv python install`, `.python-version`). The project environment is `.venv`, created by `./init.sh` with `uv sync --locked`.
- **All harness scripts and hooks run with `.venv/bin/python`**, never the system `python3`. Hook commands go through a small `sh` wrapper that fails closed when the interpreter is missing (except for the owner role, see ADR 0007).
- Harness code is **stdlib-first**. It may use the dev dependency `jsonschema`; any other import needs an ADR.
- Product **runtime dependencies** require an accepted ADR (INV-016). The product starts with none.
- **Dev dependencies** (currently pytest, ruff, pyright, import-linter, jsonschema) need owner approval. `uv.lock` is committed and only the owner changes it.
- The build backend is `uv_build` (build time only).

## Consequences

- One interpreter for everything; `doctor.py` checks that `.venv` exists and is 3.12.
- A fresh clone needs `./init.sh` before hooks work; until then hooks block non-owner sessions.
- Adding a library is a visible, reviewed decision.

## Alternatives considered

- Stdlib-only harness on system `python3`: breaks on macOS 3.9 and forces duplicate config formats.
- A separate virtualenv for the harness: two environments to keep in sync for little gain.
- Poetry or pip-tools: uv is faster, manages Python itself, and has a lockfile.
