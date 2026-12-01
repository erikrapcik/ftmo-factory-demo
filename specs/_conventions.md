# Spec conventions

These rules are strict because `harness/trace.py`, `harness/context.py` and `harness/change.py validate` parse them. Files whose name starts with `_` are not parsed for requirements.

## 1. Front matter

Every area file starts with front matter between `---` lines. The harness parses a restricted YAML subset (the same subset is used in `changes/*/proposal.md`):

- one `key: value` per line; keys are lowercase with underscores;
- values are a plain string, `null` (or empty), an integer, or an inline list `[a, b, c]` (`[]` for empty);
- no nesting, no multi-line values, no quotes needed (surrounding quotes are stripped if present);
- `#` starts a comment only at the beginning of a line.

Area file fields:

| Field | Value |
|---|---|
| `area` | Area code, uppercase letters, for example `CORE`. Several files may share one area. |
| `title` | Human title of the area or of this part of it. |
| `status` | `active` or `retired`. |
| `last_change` | ID of the last change that edited this file, for example `0001-skeleton`. |

## 2. Requirement IDs

- Format `REQ-<AREA>-<NNN>`: `AREA` is the area code, `NNN` is zero-padded to three digits.
- IDs are allocated sequentially per area and **never reused**. A removed requirement is listed in `_retired.md` with the change that removed it.
- Moving a requirement block to another file without changing its text is not a behavior change.

## 3. Requirement block

```
### REQ-CORE-001: Version command
The CLI SHALL print the package version and exit with code 0 when run with `--version`.

#### Scenario: plain version
- GIVEN the package is installed
- WHEN the user runs `orderguard --version`
- THEN stdout contains the version from package metadata
- AND the exit code is 0
```

Grammar:

- A block starts at a level-3 heading `### REQ-<AREA>-<NNN>: <title>` and ends at the next level-2 or level-3 heading or the end of the file.
- The first paragraph after the heading is the **statement**. It contains `SHALL` or `SHALL NOT` exactly once and describes observable behavior, not implementation.
- Optional paragraphs after the statement give rationale or details; they are part of the requirement text.
- One or more scenarios follow, each a level-4 heading `#### Scenario: <name>` and a list of steps.
- Steps start with `- GIVEN`, `- WHEN`, `- THEN`, or `- AND`. Order: at least one `GIVEN`, then at least one `WHEN`, then at least one `THEN`; `AND` continues the previous kind.
- Scenario names are unique within a requirement.

Words: `SHALL` and `SHALL NOT` are mandatory behavior. Use `MAY` for explicitly optional behavior. Do not use `SHOULD`: either it is required or it is not.

## 4. Test-facing interface

Exactly one file per area contains a level-2 section `## Test-facing interface` listing what acceptance tests for that area may import, one bullet per module or symbol. The modules follow the architecture declared in `config/architecture.toml`; for example:

```
## Test-facing interface
- `orderguard.testing` (all public names)
- `orderguard.app.cli.main`
```

Acceptance tests in `tests/acceptance/<area>/` may import only these names and the standard library (enforced by an architecture test).

## 5. Acceptance tests and traceability

- Acceptance tests live in `tests/acceptance/<area lowercase>/test_*.py`.
- Every test carries `@pytest.mark.req("REQ-<AREA>-<NNN>")` for each requirement it verifies.
- Every active requirement has at least one acceptance test, ideally one per scenario; test function names follow the scenario name (`plain version` becomes `test_plain_version`).
- `harness/trace.py --strict` fails on any gap.

## 6. Requirements that use the LLM

Applies once `config/architecture.toml` declares LLM use. An area whose requirements call the model must also contain a level-2 section `## Model budget` stating calls and cost limits per day and the fallback behavior when a limit is reached or the model fails (see `docs/harness.md`, operational harness conventions).
