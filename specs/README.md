# Specs

What the system does **now**. On `main`, every requirement here is implemented and covered by acceptance tests (INV-014). Unimplemented behavior lives only on change branches.

## How to read a spec

- One Markdown file per capability area (an area may be split over several files; tools find requirements by ID, not by file).
- Each requirement is a block `### REQ-<AREA>-<NNN>: <title>` with one SHALL statement and at least one scenario.
- Each area declares its **test-facing interface**: the public modules and functions acceptance tests may use.
- Formats are defined in [`_conventions.md`](_conventions.md). Removed requirement IDs are listed in [`_retired.md`](_retired.md) and never reused.

## Areas

| Area code | Title | Files | Status |
|---|---|---|---|
| RULES | Pre-trade risk rules | [`rules.md`](rules.md) | active |
| CLI | Command line interface | [`cli.md`](cli.md) | active |

## Glossary

| Term | Meaning |
|---|---|
| Area | A capability of the product with its own requirement ID prefix and test-facing interface. |
| Requirement | A single testable statement of behavior with a stable ID. |
| Scenario | A concrete GIVEN/WHEN/THEN example of a requirement; acceptance tests implement scenarios. |
| Test-facing interface | The public API that acceptance tests for an area may import. Everything else is internal. |
| Change | A unit of planned modification in `changes/`, with class, gates and its own branch. |
| Feature | A unit of implementation work in `feature_list.json`, sized for one coding session. |
