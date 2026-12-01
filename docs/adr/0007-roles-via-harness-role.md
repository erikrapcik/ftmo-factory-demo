# 0007. Roles via HARNESS_ROLE and their limits

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

Different sessions need different powers: the planner writes specs and tests, coding agents write code, the reviewer only reads, the owner may change anything. Claude Code has no built-in notion of such roles, but hook processes inherit the environment of the session that started them.

## Decision

- The role is the environment variable `HARNESS_ROLE`: `owner`, `planner`, `initializer`, `coding`, `reviewer`. Loop scripts set it when they start an agent; the owner starts interactive sessions as `HARNESS_ROLE=owner claude`.
- Unset means an undeclared interactive session: writes to protected paths are blocked like for `reviewer`, everything else is allowed, and the session start hook prints a reminder.
- The permission matrix (path globs, role, read or write, branch conditions) is **data** in `harness/common.py`. The table in `docs/harness.md` is generated from it and a test keeps them equal.
- Owner-only operations: `integrity.py lock`, `change.py approve`, edits of `harness/`, `.claude/` (including `.claude/settings.local.json`), `INVARIANTS.md`, `CLAUDE.md`, `pyproject.toml`, `uv.lock`, CI config, starting `claude`, using `--dangerously-skip-permissions`, commits with a `Harness-Lock` trailer.
- **Fail closed**: a hook error blocks the action for every role except an explicit `owner`, for whom it is logged loudly and allowed so a broken hook can be repaired.
- Agents never set or change `HARNESS_ROLE` (INV-015); `guard_bash` blocks it, and loops start agents with `--setting-sources project` so local or user settings cannot inject a role.

## Consequences

- One mechanism covers interactive and unattended sessions.
- An agent with shell access could in principle bypass hooks; the integrity lock, CI and merge review catch what matters. This limit is documented.
- The owner must remember to start sessions with the role set.

## Alternatives considered

- Separate OS users per role: strong isolation, heavy setup on a single laptop.
- Role in a file inside the repository: an agent could edit it.
