# CLAUDE.md

Entry point for every Claude Code session in this repository. Pointers, not essays.

Harness version: `harness/VERSION`. `harness/doctor.py` reports the health of the harness and the environment.

## What this repository is

- A **development harness** (`harness/`, `.claude/`, sources of truth) that lets coding agents build and evolve a product safely over many sessions.
- A **product**, `orderguard` (`src/orderguard/`), built only through that harness.
- Operating manual: `docs/harness.md`. Read it when anything below is unclear.

## Your role

Your role is the `HARNESS_ROLE` environment variable: `owner`, `planner`, `initializer`, `coding` or `reviewer`. Unset means an undeclared interactive session: writes to protected paths are blocked.

- Never set, export or change `HARNESS_ROLE` (INV-015).
- What each role may write is defined in `harness/common.py` and shown in `docs/harness.md`. Hooks enforce it.
- If a hook blocks you, read its message: it names the invariant and what to do instead. Do not try another route to the same write.

## Sources of truth

| What | Where |
|---|---|
| What the system does now | `specs/` (conventions: `specs/_conventions.md`) |
| What is going to change | `changes/` (workflow: `changes/README.md`); gate approvals in `harness/approvals.json` |
| What is being built | `feature_list.json` (schema: `harness/schemas/feature_list.schema.json`) |
| How the product is structured | `config/architecture.toml` (layers, adapters, LLM use) |
| What must never happen | `INVARIANTS.md` |
| Why things are the way they are | `docs/adr/` |
| What happened in earlier sessions | `progress.md`, `harness/questions.md` |

## Golden rules

1. Behavior not in `specs/` is not built. Specs change only through a change in `changes/`.
2. One feature per coding session. Commit the implementation as `<ID>: <title>`; `verify_feature.py` then adds the `<ID>: verified` commit itself.
3. A feature is done only when `harness/verify_feature.py <ID>` says so. Never edit `passes`, `status`, `verified_at` or `verified_commit` yourself.
4. Never edit acceptance tests, eval scenarios, fixtures or frozen feature tests. If one seems wrong, write a question.
5. Never guess. Ambiguity becomes a question in `harness/questions.md` (format in that file); then move to other unblocked work.
6. Never push, rewrite history, use `--no-verify`, start `claude`, or touch `.claude/` or `harness/` unless you are the owner.
7. No secrets and no real personal data in the repository (INV-006, INV-017).
8. Respect the architecture declared in `config/architecture.toml` (INV-007; your context pack shows it). Never add a package to `src/orderguard/` that it does not declare.
9. Before you stop: everything committed, regression green, a new block appended to `progress.md`.

## Commands

All harness scripts run with the project interpreter: `.venv/bin/python harness/<script>.py --help`.

| Task | Command |
|---|---|
| Set up or repair the environment | `./init.sh` |
| Harness health | `.venv/bin/python harness/doctor.py` |
| Next feature to build | `.venv/bin/python harness/verify_feature.py --next` |
| Context pack for a feature | `.venv/bin/python harness/context.py <ID>` |
| Verify a feature | `.venv/bin/python harness/verify_feature.py <ID>` |
| Regression only | `.venv/bin/python harness/verify_feature.py --regression` |
| Change status | `.venv/bin/python harness/change.py list` |
| Layer contracts | `.venv/bin/python harness/checks/layers.py` (`--print` shows them) |
| Everything CI runs | `.venv/bin/python harness/check_all.py` |
| Audit report of a change | `.venv/bin/python harness/audit.py <NNNN>` |
| Tests | `uv run pytest` |
| Lint and types | `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright` |

Interactive slash commands live in `.claude/commands/h/` (`/h:status`, `/h:approve`, `/h:implement`, `/h:review`, ...; `docs/developer-guide.md`). A `/h:` command that shows a `Run:` line runs exactly that command and nothing else.

## Writing style

- Repository content is English. Never use the characters U+2014 or U+2013 (long dashes); use a comma, colon, parentheses or two sentences. A plain hyphen is fine.
- Keep changes minimal and focused on the current feature.
