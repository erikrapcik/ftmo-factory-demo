# Changes

Everything that changes behavior, architecture or the harness goes through a change (ADR 0005, INV-014). The first product build is change `0002`; a bug fix is a change; an integration added later is a change; an edit of the harness itself is a change.

## 1. Classes

| Class | When | Gates |
|---|---|---|
| `fix` | Implemented behavior contradicts an existing requirement. No requirement is added, removed or changed in meaning; adding a clarifying scenario is allowed. | Gate 2 |
| `minor` | Up to 3 requirements added or modified, in one area. No new external integration, no new runtime dependency, no invariant or ADR change. | Gate 2 |
| `major` | A new area, more requirements, a new external integration or side effect, a new runtime dependency, an architecture change, or an invariant change. | Gate 1 and Gate 2 |
| `harness` | A change to the development harness itself. | Gate 1 and Gate 2 (owner-driven), bump `harness/VERSION`, entry in `docs/harness-changelog.md` |

`change.py validate` fails a change whose diff does not fit its class (for example a `minor` change that adds a runtime dependency, touches `INVARIANTS.md`, adds an ADR, or adds or modifies more than 3 requirements).

## 2. Folder

`changes/NNNN-<slug>/`, created by `harness/change.py new <slug> --class <class>` from `_templates/`:

- `proposal.md`: what and why. Front matter (restricted YAML subset, see `specs/_conventions.md`):

  | Field | Value |
  |---|---|
  | `id` | `NNNN-<slug>` |
  | `title` | short title |
  | `class` | `fix`, `minor`, `major`, `harness` |
  | `status` | see section 3 |
  | `created` | `YYYY-MM-DD` |
  | `gate1_approved_at`, `gate2_approved_at`, `implemented_at` | ISO timestamp or `null`; written only by `change.py` |
  | `ideas` | feature IDs of `idea` entries promoted by this change, `[]` if none |
  | `adrs` | ADR numbers added or superseded, `[]` if none |
  | `areas` | area codes touched, `[]` if none |

  Sections (level-2 headings, exact names). Required for every class: `Why`, `Outcome`, `Scope`, `Out of scope`, `Behavior examples`, `Spec impact`, `Open questions`. Also required for `minor`, `major` and `harness`: `Invariants and risks touched`, `Alternatives considered`, `Size estimate`.

  `Spec impact` is a table `| REQ | Impact | Summary |` with impact `ADDED`, `MODIFIED`, `REMOVED`, or `CLARIFIED` (scenarios added, statement unchanged; the only impact a `fix` may use). It must match the actual diff of `specs/` against the merge base, requirement by requirement. Moving a block between files is not listed.

- `design.md`: required for `major` and `harness`, optional otherwise. Architecture, data, interfaces, migration, rollout and rollback.
- `review.md`: reviewer subagent findings and owner decisions, appended per gate. The reviewer role may write only this file.

## 3. Lifecycle

```
draft --(gate 1, major and harness only)--> proposal-approved
      --(planner: specs, config, features, acceptance tests, eval scenarios)--> ready-for-gate-2
      --(gate 2)--> approved
      --(coding loop builds every feature of the change)--> implemented
      --(owner merges change/NNNN-<slug> into main)--> merged
any state --> rejected | withdrawn
```

`fix` and `minor` go from `draft` directly to detail planning, then `ready-for-gate-2`.

## 4. Gates

- **Gate 1, what and why.** The owner reads `proposal.md`, `design.md` and proposed ADRs. Nothing executable exists yet, so rejecting is cheap. `HARNESS_ROLE=owner .venv/bin/python harness/change.py approve NNNN --gate 1`.
- **Gate 2, exact behavior.** On the change branch the planner has edited `specs/`, added `todo` features with `change: NNNN-<slug>`, written acceptance tests with `@pytest.mark.req(...)`, eval scenarios if LLM behavior changes, and behavior configuration in `config/` if the change defines it. The reviewer subagent has reviewed against `INVARIANTS.md`, ADRs and conventions, and `change.py validate` passes. `HARNESS_ROLE=owner .venv/bin/python harness/change.py approve NNNN --gate 2` records the timestamp and re-locks protected files. From now on acceptance tests, eval scenarios and `config/` are frozen for coding agents.
- `approve` refuses without the owner role, refuses gate 2 of a `major` or `harness` change without gate 1, and refuses when `validate` fails.
- **The gate record.** Approvals are recorded in `harness/approvals.json`, which only the owner's `change.py new` (opened), `approve` (gate 1, gate 2), `close` (implemented), `mark-merged`, `reject` and `withdraw` (final) write, each with a re-lock and the `Harness-Lock: owner` trailer. The `status` and gate timestamps in `proposal.md` are derived information; `change.py validate` fails when they disagree with the record, and every lifecycle decision (ready, approve, close, the coding loop, the planner mode, the integrity check) reads the record.

## 5. Branches

- `main` receives only merges of finished changes. No agent works on `main`; the coding loop refuses to run there.
- `change.py new` creates and switches to `change/NNNN-<slug>`. Planning and building happen there. When merged, its spec edits become the spec on `main`.

## 6. CLI

| Command | Effect |
|---|---|
| `change.py new <slug> --class <c> [--from-idea F0xx ...] [--brief TEXT\|PATH] [--no-start]` | owner only: allocate the next ID, create the folder from templates, create and switch to the branch, record it as opened; with a brief, save it as `brief.md` and start the planner (harness 2.1.0) |
| `change.py list [--status <s>]`, `change.py show NNNN` | inspect changes |
| `change.py validate [NNNN]` | front matter, sections, spec impact vs diff, class heuristics, REQ coverage by acceptance markers, feature REQ references, protected files vs class |
| `change.py approve NNNN --gate 1\|2 [--no-start]` | owner only; then starts the next step in a new Terminal window: the planner in detail mode after gate 1, the coding loop and a status window after gate 2 (`harness/launch.py`, harness 2.1.0) |
| `change.py close NNNN` | owner only: all features `done`, `trace.py --strict` and `check_all.py` green; records `implemented`, re-locks, prints the PR description |
| `change.py mark-merged NNNN`, `reject NNNN --reason ...`, `withdraw NNNN --reason ...` | final states |

## 7. Typical paths

- **New capability:** `change.py new <slug> --class major` (or `/h:new` in Claude Code, `docs/developer-guide.md`), planner draft mode writes the proposal, gate 1, planner detail mode, gate 2, coding loop, `close`, PR, merge.
- **Bug:** `change.py new <slug> --class fix`, write a failing acceptance test that reproduces the bug against the existing requirement plus one `fix` feature, gate 2, coding loop, `close`, merge.
- **Harness improvement:** `change.py new <slug> --class harness`, owner-driven, both gates recorded, `harness/VERSION` bump, changelog entry.
