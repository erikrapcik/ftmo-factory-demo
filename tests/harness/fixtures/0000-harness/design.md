# 0000. development harness bootstrap: design

## Architecture

Three layers (ADR 0002): the inner harness (Claude Code, configured through `.claude/` and CLI flags), the development harness (this change), and the operational harness inside the product (reserved in `src/product/agent/`). The development harness is stdlib-first Python run with `.venv/bin/python`:

- `harness/common.py`: configuration from `[tool.harness]`, roles and the permission matrix as data, git helpers, parsers for front matter, specs, features, questions and progress.
- Scripts: `integrity.py`, `verify_feature.py`, `change.py`, `trace.py`, `context.py`, `backlog.py`, `doctor.py`, `report.py`, `gen_docs.py`, `run_agent_loop.py`, `plan.py`, `agent_session.py`, `check_all.py`, and `checks/` (prompt versions, secret scan, lock trailers, PR gate, pre-commit).
- Claude Code integration: `.claude/settings.json`, hooks in `.claude/hooks/` behind the fail-closed launcher `harness/bin/hook`, the `reviewer` subagent, `/h:` commands.
- Enforcement outside Claude Code: git hooks in `harness/git-hooks/`, CI in `.github/workflows/ci.yml`.

## Data

- `feature_list.json` (schema version 2) with volatile fields written only by scripts.
- `harness/protected.lock`: sha256 of protected files plus frozen feature tests.
- `harness/logs/*.jsonl` (sessions, hooks, verify) and `harness/state/` (loop lock, attempts, session starts), gitignored.
- `evals/baseline.json` per mode, `evals/results/*.jsonl` gitignored.

## Interfaces

Every script has `--help`, exit codes 0 (ok), 1 (check failed) and 2 (usage or blocked), and `--json` where other scripts consume it. Hooks read Claude Code's hook JSON on stdin and block with exit 2. The eval target is `target(scenario, context) -> str`.

## Migration

None: the repository was empty. Later harness changes go through the `harness` class, bump `harness/VERSION` and add an entry to `docs/harness-changelog.md`.

## Rollout and rollback

Rollout: `./init.sh` on a fresh clone, then `harness/doctor.py`. The owner starts interactive sessions as `HARNESS_ROLE=owner claude`. Rollback: hooks can be disabled only by the owner (removing the registration in `.claude/settings.json`); the integrity lock and CI keep working independently.
