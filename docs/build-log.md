# Build log

How this prototype was built: what I delegated to agents, what I reviewed, what I wrote by hand, what went wrong, and how much time it took. The full design is in the case study document submitted with this repository.

## Time

The case study itself took about 13 hours of elapsed time (30 November afternoon to 1 December evening), most of it agents planning, building and testing unattended. That time was not spent watching them: while they ran I reviewed the previous step, worked on the design document, or was away from the desk. My own hands-on work in that time (writing briefs, reviewing, deciding at gates, directing the sessions) I estimate at 4 to 6 hours. The harness this builds on was built in the three days before (27 to 30 November) for my own project, and is not counted here. The elapsed time is far longer than the suggested four hours, by choice: I invested in turning an existing harness into a versioned factory (`agent-harness-template`) instead of a one-off demo. What I cut to stay focused: the guarded path for non-engineers, sandboxed runners and the cost dashboard are designed, not built.

Change 0001 of orderguard took 9 agent sessions (2 planner, 7 coding), 339 turns and an indicative 10.74 USD. The last feature was committed about 10 minutes after I approved gate 2; the change was closed 22 minutes after it.

## Delegated, reviewed, written by hand

- **Delegated to agents:** almost all code, tests, specs and documentation, in Claude Code sessions and in the unattended loops of the harness (planner, reviewer, coding agents).
- **Written by me:** the harness specification (roles, permission matrix, gates, verify, integrity lock, milestones and their acceptance checks), the product brief (`changes/0001-orderguard-v1/brief.md`), every gate decision and the answers to the planner's 12 questions (in the proposal), the acceptance of ADR 0009.
- **Reviewed by me:** each milestone of the harness, each gate of each change, each template release before it was tagged, and every harness update before `adopt.py` relocked it.

## What happened and what went wrong

| Date | What happened | What went wrong or what I decided |
| --- | --- | --- |
| 1 Dec | Independent review by a separate, stronger model (read-only) | Confirmed every example of the brief. Found: non-finite and very large numbers escaping input validation, a forged owner approval possible through a test file, `done` not cross-checked against verify commits, and claims in my document that went further than the repository. See `docs/independent-review.md`. I corrected the document; the product bugs go back through the factory as a `fix` change; the harness findings are on the ratchet list. |
| 1 Dec | First real `copier update` of this project (template v2.1.0 to v2.2.0) | 23 harness files changed, no project file, no conflict; all checks green; one `adopt` commit with the owner trailer. |
| 1 Dec | PR check went red after `/h:merged` | The PR gate accepts only `implemented`, but the documented order marks the change `merged` before the merge. Harmless (main green); harness bug noted for the next release. |
| 1 Dec | orderguard 0001 from brief to 7 verified features | The reviewer agent found that a test for exact decimals would pass with binary floating point money; fixed before gate 2. |
| 1 Dec | Template v2.2.0: one command to a working project | First real use needed four manual setup commands, and `/h:status` crashed without the environment. |
| 1 Dec | Template v2.1.0: approvals trigger the next step, fixed developer commands | Using the factory as a developer showed the flow was not usable: a terminal after every gate, free-text steps. |
| 30 Nov | Template v2.0.0: product shape declared by the first change | The second product exposed assumptions of the first in the skeleton (an LLM layer, a scheduler). |
| 30 Nov | Template CI failed at start | An agent wrote a workflow with invalid YAML that no local test checked; workflow linting added as a ratchet. |
| 30 Nov | Template v1.3.0 and v1.4.0 extracted from the first product | Added audit report, security scan, diff cap per feature, regression check before each session. |
| 30 Nov | First product's loop stalled | Two frozen tests forbade a future feature; the agent asked instead of editing them; I decided. |
| 29 Nov | Usage limits at night counted as failures | The loop now waits for the reset and continues the same feature. |
| 27 Nov | Planner could approve its own change | Approvals moved to a protected record only owner commands write. |
| 27 Nov | CI red only on pull requests | A CI variable leaked into the harness's own tests; every test now runs in a clean environment. |
| 27 Nov | First initializer believed the shell was broken | Its first command was missing from the allowlist; prompts and allowlists are now checked against each other. |

## Known open items

- Product: the findings of the independent review (B2, B3, M2, m1 and the test gaps) are fixed by the next change, which I run live in the session.
- Harness: role identity is an environment variable (B1); `done` is not cross-checked against verify commits (M1); planner commits lack the role trailer (m11); the PR gate rejects `merged`. These are on the template's ratchet list.
