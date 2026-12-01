---
id: 0001-orderguard-v1
title: orderguard v1
class: major
status: implemented
created: 2026-12-01
gate1_approved_at: 2026-12-01T12:11:12+00:00
gate2_approved_at: 2026-12-01T15:07:33+00:00
implemented_at: 2026-12-01T15:29:25+00:00
ideas: []
adrs: [0009]
areas: [RULES, CLI]
---

# 0001. orderguard v1

## Why

The product does not exist yet: `src/orderguard/` holds only the test-facing package and `config/architecture.toml` declares no layers. The owner's brief (`brief.md` in this folder) asks for a pre-trade check: before a trader sends an order, a tool answers ACCEPT or REJECT against a small set of configurable risk rules, and every rejection names each broken rule with a stable reason code and a short explanation. Today a trader (synthetic, in this demo) has no automated way to catch an order that would break a risk limit before it is sent.

This is the first product change, so it also decides the product's architecture (INV-007, ADR 0004).

## Outcome

After this change:

- `orderguard check ...` reads a synthetic account from a TOML file, takes an order from command line options and prints `ACCEPT` (exit code 0) or `REJECT` followed by one line per broken rule (exit code 1). Invalid input prints an error and exits with code 2, never ACCEPT or REJECT.
- `orderguard check ... --json` prints the same decision as JSON.
- `orderguard --version` prints the package version.
- A library function performs the same check for an account, an order, a request time and a rule configuration, and returns the decision with its ordered reasons.
- All limits (risk per order, daily loss limit, allowed instruments with pip values, closed trading window and its time zone) come from a TOML configuration file, never from code.
- Every example of sections 4 and 5 of the brief is an acceptance test, and all harness checks are green.
- `config/architecture.toml` declares the layers `app > usecases > domain`, the adapter package `infra`, the pure layer `domain`, and no LLM use (ADR 0009).

## Scope

- Five rules, each with its own reason code: `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`.
- Reporting of all broken rules in that fixed order; rule 2 (risk) is skipped when the order has no usable stop loss or the instrument is not allowed, because its risk cannot be computed.
- Decimal arithmetic for all money; amounts shown with two decimals.
- Rule configuration file with the synthetic defaults of the brief (section 3), written in `config/` at gate 2.
- Account file format (TOML) and synthetic account fixtures for the acceptance tests.
- CLI `check` command with text and JSON output, exit codes 0, 1 and 2, explicit `--at` time or the current time from the Clock port, and `--version`.
- The library function and its data types.
- Architecture declaration and ADR 0009.

## Out of scope

As stated in the brief, section 7:

- Losses of open positions (floating profit and loss). Planned as change 0002, which modifies the daily loss rule.
- Real market data, live pip values, currency conversion, accounts in currencies other than USD.
- Persistence, history of decisions, a server or an API.
- Any broker integration or sending of orders.
- An LLM.

Also not in this change: the side of the order (buy or sell) influencing any rule (no rule in the brief uses it), more than one closed trading window per week, holidays.

## Behavior examples

All examples use the synthetic account `demo-01`: currency USD, equity 100,000.00, start-of-day equity 100,000.00, realized loss today 1,200.00, request time Wednesday 2026-12-02 10:00 UTC, and the default configuration (risk per order 1 % of equity, daily loss limit 5 % of start-of-day equity, EURUSD 10.00, GBPUSD 10.00, USDJPY 6.50 USD per lot, closed from Friday 21:00 to Sunday 23:00 UTC).

| # | Situation | Result |
|---|---|---|
| 1 | EURUSD buy 2 lots, stop loss 30 pips | ACCEPT (risk 600.00, limit 1,000.00) |
| 2 | EURUSD buy 2 lots, no stop loss | REJECT `STOP_LOSS_REQUIRED` |
| 3 | EURUSD buy 2 lots, stop loss 0 pips | REJECT `STOP_LOSS_REQUIRED` |
| 4 | EURUSD buy 5 lots, stop loss 20 pips | ACCEPT (risk 1,000.00 equals the limit) |
| 5 | EURUSD buy 5 lots, stop loss 30 pips | REJECT `RISK_PER_TRADE_EXCEEDED`, message `risk 1500.00 USD exceeds limit 1000.00 USD` |
| 6 | USDJPY sell 4 lots, stop loss 40 pips | REJECT `RISK_PER_TRADE_EXCEEDED` (risk 1,040.00) |
| 7 | Realized loss today 4,999.99, EURUSD buy 2 lots, stop loss 30 pips | ACCEPT |
| 8 | Realized loss today 5,000.00, same order | REJECT `DAILY_LOSS_LIMIT_REACHED` |
| 9 | Realized loss today 6,100.00, EURUSD buy 0.1 lots, stop loss 10 pips | REJECT `DAILY_LOSS_LIMIT_REACHED` |
| 10 | GBPUSD buy 1 lot, stop loss 25 pips | ACCEPT |
| 11 | BTCUSD buy 1 lot, stop loss 25 pips | REJECT `INSTRUMENT_NOT_ALLOWED` |
| 12 | EURUSD buy 2 lots, stop loss 30 pips, Friday 2026-12-04 20:59 UTC | ACCEPT |
| 13 | Same order, Friday 2026-12-04 21:00 UTC | REJECT `OUTSIDE_TRADING_WINDOW` |
| 14 | Same order, Saturday 2026-12-05 12:00 UTC | REJECT `OUTSIDE_TRADING_WINDOW` |
| 15 | Same order, Sunday 2026-12-06 22:59 UTC | REJECT `OUTSIDE_TRADING_WINDOW` |
| 16 | Same order, Sunday 2026-12-06 23:00 UTC | ACCEPT |
| 17 | BTCUSD, no stop loss, Saturday 12:00 UTC | REJECT `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW` (in this order) |
| 18 | EURUSD 5 lots, stop loss 30 pips, realized loss 5,000.00 | REJECT `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED` (in this order) |

Command line (the account path is illustrative; the test fixture is `tests/acceptance/cli/fixtures/accounts/demo-01.toml`, Q2):

```
$ orderguard check --account demo-01.toml --instrument EURUSD --side buy \
    --lots 2 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z
ACCEPT                                   (exit code 0)

$ orderguard check --account demo-01.toml --instrument EURUSD --side buy \
    --lots 5 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z
REJECT
  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD
                                         (exit code 1)

$ orderguard check ... --lots 5 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z --json
{"decision": "REJECT", "reasons": [{"code": "RISK_PER_TRADE_EXCEEDED", "message": "risk 1500.00 USD exceeds limit 1000.00 USD"}]}
                                         (exit code 1)

$ orderguard check --account missing.toml ...   -> error on stderr, exit code 2
$ orderguard check ... --lots -1 ...            -> error on stderr, exit code 2
$ orderguard check ... --at yesterday ...       -> error on stderr, exit code 2
$ orderguard check ... --colour red ...         -> error on stderr, exit code 2
$ orderguard --version                          -> the package version, exit code 0
```

## Spec impact

Two new areas: `RULES` (`specs/rules.md`, the check itself, library level) and `CLI` (`specs/cli.md`, the command line). The detail session split the provisional REQ-CLI-005 (invalid input) into three requirements (command line, account file, rule configuration) and added REQ-RULES-010 for the naive request time that `design.md` already described.

| REQ | Impact | Summary |
|---|---|---|
| REQ-RULES-001 | ADDED | The check returns ACCEPT with no reasons when no rule is broken, otherwise REJECT with every broken rule as a reason (code and message) |
| REQ-RULES-002 | ADDED | Stop loss required: missing or zero stop loss gives `STOP_LOSS_REQUIRED` |
| REQ-RULES-003 | ADDED | Allowed instruments: an instrument not in the configuration (exact, case-sensitive) gives `INSTRUMENT_NOT_ALLOWED` |
| REQ-RULES-004 | ADDED | Trading window: a request from the configured close (inclusive) to the configured reopen (exclusive), in the configured time zone, gives `OUTSIDE_TRADING_WINDOW`; the period may wrap over the end of the week |
| REQ-RULES-005 | ADDED | Daily loss limit: realized loss today at or above the configured percentage of start-of-day equity gives `DAILY_LOSS_LIMIT_REACHED` |
| REQ-RULES-006 | ADDED | Risk per order: lots x stop loss pips x pip value above the configured percentage of equity gives `RISK_PER_TRADE_EXCEEDED` with the risk and the limit in the message; not evaluated without a stop loss or for a not allowed instrument |
| REQ-RULES-007 | ADDED | Several broken rules are reported in the fixed order of the brief |
| REQ-RULES-008 | ADDED | Comparisons use exact decimal values; only amounts in messages are rounded, to two decimals half up |
| REQ-RULES-009 | ADDED | All limits come from the rule configuration passed to the check; a changed limit changes the decision without a code change |
| REQ-RULES-010 | ADDED | A request time without time zone raises `ValueError` |
| REQ-CLI-001 | ADDED | `check` prints `ACCEPT` and exits 0, or `REJECT` with one indented line per reason and exits 1 |
| REQ-CLI-002 | ADDED | `--json` prints the decision as one line of JSON with reasons in rule order |
| REQ-CLI-003 | ADDED | The account is read from a TOML file in the documented format, amounts as exact decimals |
| REQ-CLI-004 | ADDED | `--at` sets the request time; without it the current time from the clock is used |
| REQ-CLI-005 | ADDED | Invalid command line input (unknown or missing option, invalid side, lots or stop loss, malformed time) prints an error on stderr, nothing on stdout, and exits 2 |
| REQ-CLI-006 | ADDED | `--version` prints `orderguard <version>` and exits 0 |
| REQ-CLI-007 | ADDED | The rule configuration is read from `--config` or from `config/orderguard.toml` in the current working directory (Q1) |
| REQ-CLI-008 | ADDED | An account file that is missing, not TOML or not in the account file format is invalid input (exit 2) |
| REQ-CLI-009 | ADDED | A rule configuration file that is missing, not TOML or not in the rule configuration format is invalid input (exit 2) |

## Invariants and risks touched

- **INV-007 (architecture).** This change declares the product's architecture for the first time: `app > usecases > domain`, adapters in `infra`, `domain` pure, no LLM. New ADR to be added to the index by the owner when accepted:

  | ADR | Title | Status |
  |---|---|---|
  | [0009](0009-orderguard-architecture.md) | orderguard architecture: pure rule domain, use cases, CLI composition root, infra adapters | proposed |

- **INV-008 (clock).** The default request time is the current time, read only through a Clock port implemented in `infra.clock`. Tests always give the time explicitly or use a fixed clock from `orderguard.testing`.
- **INV-016 (dependencies).** No runtime dependency: TOML is read with the standard library `tomllib`, decimals with `decimal`, time zones with `zoneinfo`, the CLI with `argparse`. `pyproject.toml` keeps `dependencies = []`.
- **INV-017 (synthetic data).** Accounts, instruments, pip values and limits are synthetic, as the brief requires.
- **INV-012 (deterministic tests).** Acceptance tests call the CLI entry function in process with an explicit `--at` and temporary or fixture files; no network, no real clock.
- **INV-009, INV-010, INV-013** stay inactive: `[llm] enabled = false`.
- **INV-011** not touched: orderguard only answers; it sends nothing anywhere.
- **Owner-only files.** `pyproject.toml` is owner-only. The console script `orderguard` needs `[project.scripts] orderguard = "orderguard.app.cli:main"`, and the version printed by `--version` comes from `[project] version` (currently `0.0.0`). The owner made both edits with the answers to Q1 to Q12 (version `0.1.0`); acceptance tests call `orderguard.app.cli.main(argv)` in process, so they do not depend on the console script being installed.
- **Risks.**
  - Binary floating point slipping into money (for example by reading TOML numbers as `float`): boundaries such as 1,000.00 equal to the limit would break. Mitigated by REQ-RULES-008, by reading TOML with `parse_float=Decimal`, and by boundary acceptance tests.
  - Time zone handling: `zoneinfo` reads every zone, `UTC` included, from the system time zone database, so the trading window rule and every CLI test depend on it. macOS and the CI runner provide it; a system without it would fail these tests rather than pass them wrongly.
  - Messages are part of the observable behavior (text and JSON output); the detail session fixes their exact text in the specs, so changing them later is a change.

## Alternatives considered

- **Two layers only (`app > domain` with `infra`).** Smaller, but then the CLI itself would orchestrate loading the configuration and the account, choosing the time and running the check, and a second entry point (a library caller, a later server) would repeat that. The owner's suggestion of a `usecases` layer keeps the CLI thin; it costs one small module.
- **Limits as Python constants.** Rejected by the brief: all limits come from configuration.
- **A third-party CLI or TOML library (click, typer, tomli-w, pydantic).** Each is a runtime dependency (INV-016, ADR needed) for something the standard library does well enough at this size.
- **Floats with rounding at comparison time.** Fragile at exactly the boundaries the brief tests; decimal arithmetic is simpler to reason about.
- **Stop at the first broken rule.** The brief requires every broken rule to be reported.

## Size estimate

7 features (`feature_list.json`, F001 to F007), 7 to 9 coding sessions:

1. F001: domain types, check function, stop loss and allowed instrument rules, testing builders.
2. F002: daily loss limit and risk per order rules, exact decimals, limits from configuration.
3. F003: trading window rule with time zone, fixed order of reasons.
4. F004: CLI `check` with text output, TOML adapters for account and configuration, use case, clock adapter, `--at`, `--config`.
5. F005: CLI `--json` and `--version`.
6. F006: invalid command line input (exit 2).
7. F007: validation of the account file and the rule configuration (exit 2).

19 requirements in two areas, 95 acceptance tests. F004 is the largest feature (four new modules); its estimate is well under the `max_diff_lines` cap of 600 because the domain ports already exist from F001.

## Open questions

Each question has a proposed answer. The owner can accept it, change it or reject it. Q1, Q2, Q6 and Q7 shape the interfaces in `design.md` and block gate 1; the others are needed before the detail session writes the specs and can be answered at gate 1 together.

**Blocking gate 1**

- **Q1. Where does the CLI find the rule configuration?** The brief's CLI examples have no configuration option. Proposal: an optional `--config PATH`; without it, `config/orderguard.toml` relative to the current working directory. A missing or invalid configuration file is invalid input (exit 2). (The package itself may contain only code and JSON schemas, so the defaults cannot ship inside it.)
  - Owner decision (2026-12-01): accepted as proposed.
- **Q2. Where do the synthetic account files live?** The brief shows `fixtures/accounts/demo-01.toml` at the repository root; the planner may not create a root `fixtures/` folder, and acceptance test data belongs to the owner-approved, frozen test paths. Proposal: `tests/acceptance/cli/fixtures/accounts/demo-01.toml` (and variants for the other realized losses); tests that need other values write a temporary file.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q6. Version.** `--version` prints `[project] version` from `pyproject.toml`, currently `0.0.0`, and the console script is not declared yet. Proposal: the owner sets the version to `0.1.0` and adds `[project.scripts] orderguard = "orderguard.app.cli:main"` before gate 2 (both owner-only edits); the acceptance test checks that the printed version equals the installed package metadata, not a literal.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q7. Library function signature.** The brief says the function "takes an account, an order and a time". The limits come from configuration, so the function needs them too. Proposal: `orderguard.domain.check(account, order, at, rules) -> Decision`, where `rules` is the loaded rule configuration, plus `orderguard.usecases.check_order(...)` that loads configuration and account through ports. Alternative: the library function loads the default configuration file itself (then it is not pure).
  - Owner decision (2026-12-01): accepted as proposed.

**Needed before the detail session**

- **Q3. Messages for the other four reason codes.** The brief gives only the risk message. Proposal (amounts with two decimals, no thousands separator, like the brief's example):
  - `STOP_LOSS_REQUIRED`: `stop loss is required`
  - `INSTRUMENT_NOT_ALLOWED`: `instrument BTCUSD is not allowed`
  - `OUTSIDE_TRADING_WINDOW`: `trading window is closed from Friday 21:00 to Sunday 23:00 UTC`
  - `DAILY_LOSS_LIMIT_REACHED`: `realized loss today 5000.00 USD reached daily limit 5000.00 USD`
  - `RISK_PER_TRADE_EXCEEDED`: `risk 1500.00 USD exceeds limit 1000.00 USD` (from the brief)
  - Owner decision (2026-12-01): accepted as proposed.
- **Q4. Text output layout with several reasons.** The brief shows one reason: two spaces, the code, two spaces, the message. Proposal: the same for every line, no column alignment between codes of different length.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q5. Input validation.** Proposal, all as invalid input (exit 2): lots zero or negative; negative stop loss pips (zero stays `STOP_LOSS_REQUIRED`, as in the brief); side other than `buy` or `sell`; a number that is not a decimal; an account with currency other than USD, negative equity, start-of-day equity zero or negative, or negative realized loss; an account file missing a field. Lots and pips may be any positive decimal (no minimum lot step); fractional pips are allowed.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q8. Time format of `--at`.** Proposal: ISO 8601 with an explicit offset (`Z` or `+01:00`); a time without an offset is invalid input. The time is converted to the configured time zone before the window rule is applied.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q9. Instrument names.** Proposal: exact, case-sensitive match; `eurusd` is `INSTRUMENT_NOT_ALLOWED`.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q10. Rounding.** Proposal: comparisons use exact decimal values (no rounding); only displayed amounts are rounded to two decimals, half up. Example: equity 12,345.67 gives a risk limit of 123.4567 USD, so a risk of 123.46 is rejected, and the message shows `limit 123.46 USD`. The owner may prefer rounding the limit to cents before comparing; then a risk of 123.46 would be accepted.
  - Owner decision (2026-12-01): accepted as proposed. Reason: for the risk limit it is safer to reject a boundary case than to let it pass through rounding.
- **Q11. ACCEPT in JSON.** Proposal: `{"decision": "ACCEPT", "reasons": []}`.
  - Owner decision (2026-12-01): accepted as proposed.
- **Q12. Configurable trading window.** Proposal: exactly one weekly closed period, given as a start weekday and time and an end weekday and time in the configured IANA time zone (default `UTC`). The period may wrap over the end of the week (as Friday to Sunday does). Holidays and several periods are out of scope.
  - Owner decision (2026-12-01): accepted as proposed.

**Decided in detail mode, to check at gate 2**

None of these blocks a feature; each is written into the specs and acceptance tests, so approving gate 2 approves them. Changing one now is cheap.

- **Q13. Details the brief and Q1 to Q12 left open.**
  1. Unknown keys in the account file or the rule configuration are invalid input (exit 2), as `design.md` proposed; they usually mean a typo.
  2. Rule configuration values: percentages and pip values must be more than zero; an empty `[instruments]` table is valid (every order is then `INSTRUMENT_NOT_ALLOWED`); a weekly time is a lowercase English weekday, a space and `HH:MM`; `closed_from` equal to `closed_until` is invalid; an unknown time zone name is invalid (REQ-CLI-009).
  3. Account file: `id` must be a non-empty string; amounts must be TOML numbers (a quoted `"100000.00"` is invalid) (REQ-CLI-008).
  4. `--lots` and `--stop-loss-pips` must be finite numbers: `NaN` and `Infinity` are invalid like `abc` (REQ-CLI-005). Other spellings Python's `Decimal` accepts (`1e2`, `1_000`) and other ISO 8601 forms with an offset for `--at` (`+0100`, basic format) MAY be accepted; they are not tested. `orderguard` without a command is invalid input; `--help` MAY exist and is not specified.
  5. Error messages are only required to contain `error:` on stderr; their exact wording is left to the implementation and is not tested.
  6. `--version` prints `orderguard 0.1.0` (the program name, a space, the version), following `design.md`.
  7. `main(argv, *, clock=None)` takes an optional clock so that the default request time can be tested with `orderguard.testing.FixedClock` (`design.md`, Interfaces).
  8. One acceptance test uses the real time zone `Europe/Prague` to prove that a configured zone other than UTC works (REQ-RULES-004, scenario "configured time zone"). Like every zone read through `zoneinfo` (also `UTC`), it needs the system time zone database, present on macOS and on the CI runner. The domain resolves the zone name itself with `zoneinfo` (`design.md`, Architecture).
  9. `orderguard.testing.default_rules()` and `demo_account()` build the defaults in memory; `config/orderguard.toml` holds the same values and is the file the CLI reads, checked by REQ-CLI-007 "shipped configuration holds the defaults".
