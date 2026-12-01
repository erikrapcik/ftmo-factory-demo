---
description: Draft a new ADR with status proposed
argument-hint: <title>
---

Draft a new architecture decision record titled: $ARGUMENTS

1. Find the next free number in `docs/adr/` (four digits, never reuse a number).
2. Create `docs/adr/NNNN-<slug>.md` from `docs/adr/template.md` with `- Status: proposed`, today's date and the current change ID (or `-`).
3. Fill Context, Decision, Consequences and Alternatives considered together with the owner. Ask rather than invent.
4. If you are the owner, add a row to the table in `docs/adr/README.md` with status `proposed`. Other roles may not edit the index: name the row in the change's proposal instead, and the owner adds it.
5. Only the owner sets `accepted`.
