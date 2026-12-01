# Gate checklists

What the owner checks before approving a gate. `/h:proposal` (gate 1) and `/h:spec` (gate 2) print the matching section from this file; `harness/flow.py` reads it by the heading `## Gate 1` and `## Gate 2`. Edit the items here, not in the commands.

## Gate 1: what and why

- [ ] Why: the problem is real and stated in the brief's terms, not the planner's.
- [ ] Outcome: you could tell from outside whether it is achieved.
- [ ] Scope and Out of scope: nothing you expected is missing, nothing you did not ask for is in.
- [ ] Behavior examples: concrete inputs and results, including one failure case.
- [ ] Spec impact: the listed requirements are the ones you expect to change.
- [ ] Class: the class still fits (a new area, integration, runtime dependency or invariant change is `major`).
- [ ] Design (major, harness): architecture, data, interfaces and rollback are decided, not deferred.
- [ ] ADRs: each new ADR states one decision with its alternatives.
- [ ] Invariants and risks: every invariant the change touches is named.
- [ ] Open questions: each is answered here or acceptable to leave to detail mode.

## Gate 2: exact behavior

- [ ] Requirements: every ADDED or MODIFIED requirement says what you want, with SHALL and scenarios.
- [ ] Acceptance tests: each requirement has a test with `@pytest.mark.req(...)` that would fail if the behavior were wrong.
- [ ] Features: each is small enough for one session and lists the requirements it builds.
- [ ] config/: every behavior setting is what you want frozen from now on (coding agents cannot change it).
- [ ] Review: no open critical or major finding of the reviewer.
- [ ] validate: `ok`, no warning you do not understand.
- [ ] Open questions: none left that block a feature.
- [ ] After approval the coding loop starts at once: you are ready for it to run.
