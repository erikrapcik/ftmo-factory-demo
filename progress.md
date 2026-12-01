# Progress log

Append-only session log. Every agent session appends exactly one block at the end; existing lines are never edited (checked by the pre-commit hook). Format:

```
## YYYY-MM-DD HH:MM | <role> | <feature ID or change ID or -> | session <id>
- Did:
- Verification: passed | failed (reason) | not applicable
- Decisions and surprises:
- Next session should know:
```

## 2026-12-01 12:43 | planner | 0001-orderguard-v1 | session 0c9bc4ed-1a60-4ebf-8dfd-a5fd24de2322
- Did: draft mode. Wrote `changes/0001-orderguard-v1/proposal.md` and `design.md` from the owner's brief, and proposed ADR 0009 (architecture: `app > usecases > domain`, adapters `infra`, pure `domain`, no LLM, no runtime dependencies).
- Verification: `change.py validate` reports only the expected draft-mode spec impact mismatches (16 provisional requirements in areas RULES and CLI, no specs written yet).
- Decisions and surprises: `pyproject.toml` and a root `fixtures/` folder are owner-only, so the console script, the version and the location of the account fixtures are open questions (Q2, Q6). The library function needs the rule configuration as an argument, which the brief does not mention (Q7).
- Next session should know: Q1, Q2, Q6 and Q7 block gate 1; Q3 to Q5 and Q8 to Q12 carry proposed answers that the detail session needs confirmed. The owner adds the ADR 0009 index row when accepting it.

## 2026-12-01 13:11 | planner | 0001-orderguard-v1 | session eb7b38fc-da64-4539-a32e-631a0d752912
- Did: detail mode. Wrote `specs/rules.md` (REQ-RULES-001 to 010) and `specs/cli.md` (REQ-CLI-001 to 009) with their rows in `specs/README.md`, `config/architecture.toml` (app > usecases > domain, adapters infra, pure domain, no LLM) and `config/orderguard.toml` (the brief's defaults). Also wrote 95 acceptance tests in `tests/acceptance/rules` and `tests/acceptance/cli` with synthetic account fixtures, and features F001 to F007. Updated proposal (spec impact, Q13, size), design and review.md. Ran the reviewer subagent and fixed its major finding and the minor findings the planner may fix. Marked the change ready for gate 2.
- Verification: `change.py validate` ok, `trace.py` 19 requirements with 0 gaps, `tests/architecture` green, and ruff and pyright clean on the acceptance tests. The acceptance tests fail at import as intended, because nothing is built yet. Two failures in `tests/harness` remain. `test_adr_index_matches_adr_files` fails because ADR 0009 has no index row (owner). `test_h23_doctor_green_on_fresh_clone_after_init` fails because the new planner files are not in the integrity lock until the gate 2 re-lock.
- Decisions and surprises: verify_feature runs ruff and pyright on the whole repository. Each acceptance file therefore carries `# pyright: reportMissingImports=false, reportAttributeAccessIssue=false` and `# isort: skip_file`. Without them, imports of modules from later features would fail earlier verifications, and ruff would sort `orderguard.*` imports differently once the module exists. The domain resolves the time zone name with `zoneinfo`. The provisional REQ-CLI-005 was split into 005, 008 and 009, and REQ-RULES-010 (naive time raises ValueError) was added. Q13 lists the detail decisions for the owner. guard_edit blocks the planner from editing ADR 0009, so its line 38 (UTC and the time zone database) is left for the owner.
- Next session should know: before or at gate 2 the owner accepts ADR 0009 and adds its index row. After gate 2 the coding loop starts with F001; F005, F006 and F007 each depend only on F004.

## 2026-12-01 16:07 | coding | F001 | session 313f1e95-5368-4d12-891c-3d497b0bd1ae
- Did: built `orderguard.domain` (model, rules_config, money, ports, rules, check) with `check()` applying STOP_LOSS_REQUIRED then INSTRUMENT_NOT_ALLOWED, and `demo_account` / `default_rules` in `orderguard.testing`. Feature tests in `tests/features/test_F001_domain.py`.
- Verification: passed
- Decisions and surprises: `RuleConfig.trading_window` is a `TradingWindow(closed_from, closed_until, timezone)` of `WeeklyTime(weekday 0-6, time)`; the weekly-time string parser lives in `orderguard.testing` only, so F005 (TOML reader) needs its own parser in infra. The `check()` parameter for the config is named `rules_config` (positional in all callers). The money helper is `display_amount`.
- Next session should know: F002 and F003 add their rules by appending to the `found` tuple in `domain/check.py` in REQ-RULES-007 order (window third, daily loss fourth, risk fifth, which needs rules 1 and 2 to have passed).

## 2026-12-01 16:08 | coding | F002 | session c763bb26-d3b3-43b2-9187-9f82e4e00bbd
- Did: added `daily_loss_limit` and `risk_per_trade` to `domain/rules.py` and appended them to the `found` tuple in `domain/check.py`. Daily limit = start_of_day_equity x percent / 100, risk limit = equity x percent / 100, both compared unrounded; `display_amount` is used only in messages. Feature tests in `tests/features/test_F002_limits.py`.
- Verification: passed
- Decisions and surprises: the risk rule returns None itself when the stop loss is missing or zero or the instrument is not configured, so it does not depend on the earlier rules' results.
- Next session should know: F003 must insert the trading window rule into `found` between `instrument_allowed` and `daily_loss_limit` to keep the REQ-RULES-007 order.

## 2026-12-01 16:09 | coding | F003 | session 77d19207-98c3-4c60-92c4-e78df49d0304
- Did: added `trading_window` to `domain/rules.py` (converts with `zoneinfo.ZoneInfo`, compares minutes in the week, handles wrap over the week end) and inserted it third in `found` in `domain/check.py`. Feature tests in `tests/features/test_F003_window.py`.
- Verification: passed
- Decisions and surprises: none; all five rules now report in the REQ-RULES-007 order.
- Next session should know: the RULES area is complete; F005, F006 and F007 depend on F004 only.

## 2026-12-01 16:10 | coding | F004 | session a37abf4d-2769-40c3-9016-decb0f768c69
- Did: added `infra.clock.SystemClock`, `infra.toml_files` (Decimal-exact readers), `usecases.check_order`, `app.cli.main` (check command, text output, `--at`, `--config`) and `testing.FixedClock`. Feature tests in `tests/features/test_F004_use_case.py`.
- Verification: passed
- Decisions and surprises: the readers only check for missing keys, TOML errors and non-numbers (raised as `InvalidInput`, printed as `error:` with exit 2); full validation of file formats and options belongs to F006 and F007. `--json` is accepted but unused.
- Next session should know: `app/cli.py` catches `InvalidInput` and `ValueError` in `_run_check`; F005 adds JSON and `--version` there, F006 and F007 tighten validation in `infra/toml_files.py` and the option parsing.

## 2026-12-01 16:11 | coding | F005 | session ffc1d86e-0e42-4690-8dd9-2d5ec516514c
- Did: added `--json` output (`_format_json`, one line via `json.dumps`) and a top-level `--version` flag to `app/cli.py`; `main` handles `--version` itself and returns 0 without SystemExit. Feature tests in `tests/features/test_F005_json_version.py`.
- Verification: passed
- Decisions and surprises: none. Early in this session I overwrote `progress.md` by mistake and restored the earlier blocks from `git show HEAD:progress.md`; `git diff` should show only the appended block.
- Next session should know: F006 and F007 still depend only on F004; error output stays plain text on stderr even with `--json`.

## 2026-12-01 16:13 | coding | F006 | session b5e658fc-29f0-48b4-9923-ffe0355eecde
- Did: moved validation of `--lots`, `--stop-loss-pips` and `--at` into argparse `type` callables in `app/cli.py` (finite decimal, lots > 0, stop loss >= 0, ISO 8601 with UTC offset), so every invalid option goes through argparse's `error:` path and `main` returns 2. Removed the unused `_decimal`. Feature tests in `tests/features/test_F006_invalid_input.py`.
- Verification: passed
- Decisions and surprises: `tests/acceptance/cli/test_cli_invalid_files.py` (REQ-CLI-008/009) still fails 11 tests; that is F007, not F006.
- Next session should know: F007 must validate account and rule file contents (unknown keys, currency, equity, time zone, closed period) in `infra/toml_files.py`; unknown time zone currently raises ZoneInfoNotFoundError from the domain.

## 2026-12-01 16:13 | coding | F007 | session d20c7ffa-e1b5-4b69-b992-325c4f83ab43
- Did: rewrote validation in `infra/toml_files.py`: exact keys for the account file, the three rule tables, `limits` and `trading_window`; currency USD, id non-empty, equity >= 0, start of day equity > 0, loss >= 0, percentages and pip values > 0, weekly time regex with lowercase weekday, closed_from != closed_until, time zone checked with `ZoneInfo`. All failures raise `InvalidInput` prefixed with the file path. Feature tests in `tests/features/test_F007_file_validation.py`.
- Verification: passed
- Decisions and surprises: none; the CLI needed no change (the default missing config case already exits 2).
- Next session should know: all seven features of change 0001 are done; next step is review and closing the change.
