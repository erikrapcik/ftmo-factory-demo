# 0001. orderguard v1: review

Append one section per gate. Reviewer findings come first, then the owner's decisions.

## Gate 2 review (2026-12-01)

Reviewer subagent on the detail-mode artifacts (specs, `config/`, acceptance tests, `feature_list.json`, proposal and design). It found no blockers. It also checked the following and found them correct: the dates, the trading window and offset arithmetic, the boundaries, the brief examples, the answers to Q1 to Q12, feature independence in build order, spec parsing, and the consistency of `config/orderguard.toml` with the spec and `default_rules`.

### Findings

| Severity | File:line | Finding | Rule |
|---|---|---|---|
| major | tests/acceptance/cli/test_cli_check.py (REQ-CLI-003 "decimal amounts are exact") | The account amounts 300.00 and 0.00 are exact in binary floating point, so reading the TOML file through `float` would still pass the test. No CLI test used a file amount that binary floating point cannot represent. | Tests must fail for a wrong implementation; REQ-CLI-003 |
| minor | docs/adr/0009-orderguard-architecture.md:3, docs/adr/README.md | Gate 1 is approved, but ADR 0009 is still `proposed` and has no row in the index. | docs/adr/README.md; ADR 0004 |
| minor | proposal.md (risks), ADR 0009:38 | The claim that the UTC default needs no time zone database is wrong: `zoneinfo` reads `UTC` from the database too. | Accurate statement of test dependencies (INV-012) |
| minor | design.md:19, feature_list.json F001, specs/rules.md | Where the time zone name is resolved (in the domain or in the adapters) was not decided, although the design says the domain does no I/O. | INV-005 (no guessing) |
| minor | specs/cli.md | Some behavior was unspecified: no command, `--help`, other number spellings (`1e2`, `1_000`) and other ISO 8601 forms. | INV-005; specs/_conventions.md (MAY) |
| minor | feature_list.json F004 | F004 is the largest feature and might exceed `max_diff_lines`. | changes/README.md; max_diff_lines |
| nit | tests/acceptance/*/test_*.py:6 | The docstrings pointed to review.md for the pyright and isort comments; the explanation is in design.md. | Accuracy of frozen artifacts |
| nit | design.md:22, 143 | The `main` signature did not include `clock`. The design promised a one-line error, but argparse prints a usage line too. | Consistency with specs/cli.md |
| nit | specs/rules.md, specs/cli.md (test-facing interface) | The interface entries said "all public names" and then gave a list. | specs/_conventions.md section 4 |
| nit | proposal.md (size estimate), tests | The test count was off by one. Some clauses had no test: GBPUSD in the shipped configuration, `Infinity` for lots, `NaN` for stop loss, a valid empty `[instruments]` table, and `-HH:MM` offsets. | Size estimate; specs/_conventions.md section 5 |

### Planner actions

- **major, decimal file amounts:** fixed. New scenario and test `file amounts binary floating point cannot represent` (REQ-CLI-003, F004): start-of-day equity 6.00 and realized loss 0.3 must give `DAILY_LOSS_LIMIT_REACHED` with limit 0.30. Read through `float`, the loss would be 0.2999... and the order would be accepted.
- **minor, ADR 0009:** owner action, the planner may not edit existing ADRs (guard_edit, INV-016). Before gate 2 the owner sets ADR 0009 to `accepted` and adds its index row (`| [0009](0009-orderguard-architecture.md) | orderguard architecture: pure rule domain, use cases, CLI composition root, infra adapters | accepted |`). Until then `tests/harness/test_governance_docs.py::test_adr_index_matches_adr_files` fails. When accepting, the owner may also correct ADR 0009 line 38, which says only zones other than UTC depend on the database. The planner cannot edit the file.
- **minor, UTC and the time zone database:** fixed in proposal.md (risks, Q13.8). ADR 0009 is left to the owner, see above.
- **minor, where the zone is resolved:** decided and written down. `RuleConfig` holds the IANA name, and `check()` resolves it with `zoneinfo` (standard library, allowed in the pure domain). The infra adapter validates the name at load time (REQ-CLI-009). This is recorded in design.md (Architecture) and in the F003 description.
- **minor, unspecified CLI behavior:** fixed in specs/cli.md. No command is invalid input (new scenario and test `no command`, F006). `--help` MAY exist. Other `Decimal` spellings and other ISO 8601 forms with an offset MAY be accepted. Recorded in proposal Q13.4.
- **minor, F004 size:** kept as one feature. The domain ports are created in F001, so F004 adds four small modules (TOML happy path, clock, use case, CLI text output). The estimate is about 400 lines including the feature's own tests, under the cap of 600. Splitting off REQ-CLI-007 would save only a few lines.
- **nit, docstrings:** fixed; they now point to `changes/0001-orderguard-v1/design.md`.
- **nit, design:** fixed (`main` signature and error output).
- **nit, interface wording:** fixed ("all public names; this area uses ...").
- **nit, count and untested clauses:** fixed. There are now 95 acceptance tests. New checks cover GBPUSD 10 lots x 10 pips accepted with the shipped configuration, `--lots Infinity`, `--stop-loss-pips NaN`, the scenario and test `empty instruments table is valid` (F007), and the scenario and test `explicit time with a negative offset` (F004).

### Owner decisions

- 2026-12-01: all planner actions accepted.
- 2026-12-01: F004 stays one feature, per the planner's size estimate.
- 2026-12-01: ADR 0009 accepted (status set, index row added, line 38 corrected: UTC also needs the time zone database).
