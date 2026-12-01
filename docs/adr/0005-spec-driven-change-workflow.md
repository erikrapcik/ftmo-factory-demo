# 0005. Spec-driven change workflow with gates

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

Agents build what they are told, and fill gaps with plausible guesses. Without a single source of truth for behavior, the product drifts from intent and nobody can tell which behavior is deliberate. The first build of the product and every later fix or extension should follow the same path.

## Decision

- `specs/` describes what the system does now, in requirement blocks with stable IDs (`REQ-<AREA>-<NNN>`) and GIVEN/WHEN/THEN scenarios. On `main` it equals implemented behavior.
- Every change of behavior, architecture or the harness is a **change** in `changes/NNNN-<slug>/` on branch `change/NNNN-<slug>`, with a class (`fix`, `minor`, `major`, `harness`) that determines its gates.
- **Gate 1** (what and why, `major` and `harness`): the owner approves `proposal.md` and `design.md` before anything executable is written.
- **Gate 2** (exact behavior, every class): the owner approves spec edits, features, acceptance tests and eval scenarios after `change.py validate` and a reviewer subagent pass. Acceptance tests are then frozen for coding agents.
- Coding agents then implement the change's features one per session; `change.py close` checks completeness; the owner merges to `main`.
- `change.py validate` detects under-classified changes (for example a `minor` change adding a dependency or more than three requirements).

## Consequences

- Behavior is reviewed before it is built, when it is cheap to change.
- Small fixes still need a change folder and a gate; the `fix` and `minor` classes keep that light.
- Tools must parse specs reliably, so the requirement format is strict (`specs/_conventions.md`).

## Alternatives considered

- Issue tracker plus free-form specs: not machine-checkable, agents cannot trace tests to requirements.
- Tests as the only specification: precise but unreadable as intent, and agents could change them.
