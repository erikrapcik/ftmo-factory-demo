# 0006. Enforcement over instruction

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

Rules written only in prompts are followed most of the time, which is not enough for unattended sessions. Claude Code offers hooks and permission rules, but its documentation states that Bash permission rules are not a security boundary, and a crashed or timed-out hook lets the action proceed.

## Decision

Every rule that matters is enforced by a tool, in layers:

1. **Permission rules** in `.claude/settings.json` and loop CLI flags (deny lists, `dontAsk` mode for unattended runs): cheap first filter.
2. **Hooks** (`.claude/hooks/`): `guard_edit` and `guard_bash` apply the role permission matrix before tool calls; `stop_check` refuses to end a session with a dirty tree, a broken lock, a red regression or no progress entry. Hooks fail closed (ADR 0007).
3. **Harness scripts**: `verify_feature.py` is the only path to a passing feature; `change.py` gates changes.
4. **Integrity lock** (`harness/protected.lock`): sha256 of every protected file, checked by the Stop hook, the pre-commit hook and CI. Only the owner re-locks; lock changes outside the frozen section need a `Harness-Lock: owner` commit trailer.
5. **CI** runs `harness/check_all.py`, the same command available locally.

Hooks are best effort; the integrity lock plus CI plus the owner's merge review are the guarantee. Rules that remain written-only are marked `review only` in `INVARIANTS.md` and are ratchet candidates. When the same failure happens twice, a check is added and recorded in `docs/harness-changelog.md`; checks that no longer earn their cost are removed the same way.

## Consequences

- Agents get immediate, specific feedback when they cross a line.
- Every check is code that needs tests (`tests/harness/`).
- The honest limits of each layer are documented in `docs/harness.md` and the README.

## Alternatives considered

- Prompt instructions only: insufficient for unattended work.
- Containers or OS sandboxing for every session: stronger, but heavier than needed for one owner on one machine; can be added later as a `harness` change.
