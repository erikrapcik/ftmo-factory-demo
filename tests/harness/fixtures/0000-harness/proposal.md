---
id: 0000-harness
title: development harness bootstrap
class: harness
status: merged
created: 2026-11-27
gate1_approved_at: null
gate2_approved_at: null
implemented_at: 2026-11-27T18:36:03+00:00
ideas: []
adrs: [0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008]
areas: []
retroactive: true
---

# 0000. development harness bootstrap

Retroactive record of the bootstrap that built the development harness itself, before the change workflow existed. It is the only retroactive change (`change.py validate` accepts `retroactive: true` only for 0000). Its gates were the owner's milestone decisions, recorded in `docs/harness-build-plan.md` and summarized in `review.md`.

## Why

Coding agents can build and evolve a product over many sessions only if something outside the agent keeps them on track: a single source of truth for behavior, roles with enforced limits, a verification step agents cannot fake, memory between sessions, and a defined path for every kind of change. Rules written only in prompts are followed most of the time, which is not enough for unattended work.

## Outcome

- Sources of truth with machine-checkable formats: `specs/`, `changes/`, `feature_list.json`, `INVARIANTS.md` (INV-001 to INV-017), ADRs 0001 to 0008.
- Roles through `HARNESS_ROLE` with the permission matrix as data, enforced by Claude Code hooks that fail closed.
- `verify_feature.py` as the only path to a passing feature, the integrity lock, the change lifecycle with two gates, traceability and context packs.
- Unattended loops (`run_agent_loop.py`, `plan.py`) with prompts for initializer, coding and planner, started only from a plain terminal.
- Quality gates in `check_all.py`, git hooks and CI; an eval framework with pass^k and a baseline.
- Self-tests for every mechanism (H01 to H25 and more), all run by `check_all.py`.

## Scope

Everything under `harness/`, `.claude/`, `.github/`, `evals/` (runner, schema, judge template, empty baseline), `tests/harness/`, `tests/architecture/`, `tests/conftest.py`, the governance documents, `pyproject.toml`, `uv.lock`, `init.sh`, and the empty layered package `src/product/`.

## Out of scope

Any product behavior. The CLI entry point exists but is not implemented; change 0001-skeleton specifies and builds it. Product areas, product ADRs and runtime dependencies arrive with change 0002-product-core.

## Behavior examples

- A coding session that edits `tests/acceptance/core/test_version.py` is blocked by `guard_edit` with a message naming INV-001 and pointing to `harness/questions.md`.
- `verify_feature.py F002` on a feature whose acceptance test fails leaves `passes: false` and logs the failing step.
- `change.py validate` rejects a `minor` change that adds a runtime dependency as under-classified.
- `run_agent_loop.py` started from Claude Code's Bash tool refuses to start because `CLAUDECODE` is set.

## Spec impact

| REQ | Impact | Summary |
|---|---|---|

## Invariants and risks touched

Introduces INV-001 to INV-017. Honest limits are listed in `docs/harness.md` section 12: hooks are heuristic and bypassable by an agent with shell access, the integrity lock plus CI plus merge review are the real guarantee, `main` has no server-side protection on a private free-plan repository, and evals reduce risk without proving correctness.

## Alternatives considered

- Prompt instructions only: insufficient for unattended work (ADR 0006).
- OS-level sandboxing per session: stronger, heavier than needed for one owner on one machine; possible later as a `harness` change.
- Third-party spec, eval or workflow frameworks: dependencies for things small enough to own (ADR 0003, ADR 0008).

## Size estimate

Milestones M0 to M7 of the bootstrap brief, one interactive owner session, about 340 self-tests.

## Open questions

None for this change. Real `claude -p` output fields are confirmed in change 0001 (first real loop session).
