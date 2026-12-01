# 0001. Record architecture decisions

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

The repository is built mostly by coding agents across many sessions with no shared memory. Decisions that are not written down get re-litigated or silently reversed by a later session. The repository is also shown to others as a portfolio piece, so the reasoning behind it should be readable.

## Decision

We will record every significant product or harness decision as an ADR in `docs/adr/` using Michael Nygard's format (context, decision, consequences, alternatives considered). Numbers are sequential and never reused. Only the owner accepts an ADR. Accepted ADRs are superseded, never rewritten. Context packs given to agents include the titles and decisions of ADRs linked to the area they work on.

## Consequences

- Agents can read why a constraint exists instead of guessing.
- Writing an ADR is a small cost on every significant decision.
- New runtime dependencies and product platform choices have a fixed place to be justified (INV-016).

## Alternatives considered

- Decisions in commit messages or `progress.md` only: not discoverable, mixed with routine notes.
- A single design document: grows without structure and hides when a decision changed.
