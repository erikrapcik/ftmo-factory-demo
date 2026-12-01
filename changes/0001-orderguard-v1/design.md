# 0001. orderguard v1: design

Interfaces below follow the owner's answers to the open questions in `proposal.md` (Q1 to Q12, all accepted as proposed) and the detail-mode decisions in Q13. The binding text is in `specs/rules.md` and `specs/cli.md` (sections "Interface details", "Account file format", "Rule configuration format").

## Architecture

First change of the product: it declares the architecture (INV-007, ADR 0004). Decision record: ADR 0009 (`docs/adr/0009-orderguard-architecture.md`, proposed).

```
            orderguard.app            composition root: CLI (argparse), wiring, output formatting
              |        \
              v         v
  orderguard.usecases   orderguard.infra   adapters: TOML account and rule file readers, system clock
              |          /
              v         v
        orderguard.domain                 pure: types, decimal money, the five rules, check(), ports
```

- `domain` (pure, standard library only): data types, the rules, `check()`, and the ports (`Clock`, `AccountSource`, `RuleSource`) as `typing.Protocol` classes. No I/O, no clock, no TOML. One exception by decision of the detail session: `RuleConfig` holds the trading window's time zone as its IANA name, and `check()` resolves it with `zoneinfo.ZoneInfo` (standard library), which reads the system time zone database; the name is also needed for the message of REQ-RULES-004. `infra.toml_files` validates the name when it loads the configuration (REQ-CLI-009), so an unknown zone never reaches `check()` through the CLI.
- `usecases`: `check_order()`, which obtains the rule configuration and the account through the ports, takes the request time from the argument or from the `Clock` port, and calls `domain.check()`. Imports only `domain`.
- `infra` (adapters): `infra.toml_files` (reads and validates the account file and the rule file with `tomllib`, numbers parsed as `Decimal`), `infra.clock` (system clock in UTC; the only module allowed to read the time, per the default `clock_modules`). Imports only `domain`.
- `app` (composition root): `app.cli` with `main(argv: list[str] | None = None, *, clock: Clock | None = None) -> int`: parses arguments, builds the adapters, calls `usecases.check_order()`, prints text or JSON, returns the exit code. The only layer that imports `infra`.
- `testing`: fakes for acceptance and unit tests, for example `FixedClock(at)`, in-memory account and rule sources, and builders for synthetic accounts and orders.

Complete proposed content of `config/architecture.toml` (written in the detail session, after gate 1):

```toml
# Architecture declaration of the product (INV-007). Declared by change 0001-orderguard-v1,
# decision record ADR 0009. See docs/harness.md, section 10.

[layers]
# Layers from top to bottom; each imports only layers below it. order[0] is the composition
# root (entry points, wiring of adapters to ports).
order = ["app", "usecases", "domain"]
# Package with the adapters (TOML files, clock); imported only by the composition root, and
# it imports only the pure layers.
adapters = "infra"
# Layers that import only the standard library and themselves.
pure = ["domain"]
# Test-facing package; nothing else in src imports it.
testing = "testing"

[llm]
# orderguard calls no LLM (brief, section 1).
enabled = false
```

Proposed modules (each well under the 300-line module limit):

| Module | Content |
|---|---|
| `orderguard/domain/model.py` | `Account`, `Order`, `Side`, `Reason`, `Decision`, `ReasonCode` |
| `orderguard/domain/rules_config.py` | `RuleConfig`, `TradingWindow`, `Instrument` |
| `orderguard/domain/money.py` | decimal helpers: percentage of an amount, display with two decimals (half up) |
| `orderguard/domain/rules.py` | one function per rule |
| `orderguard/domain/check.py` | `check()`: runs the rules in the fixed order and builds the `Decision` |
| `orderguard/domain/ports.py` | `Clock`, `AccountSource`, `RuleSource` protocols; `InvalidInput` error |
| `orderguard/usecases/check_order.py` | `check_order()` |
| `orderguard/infra/toml_files.py` | `TomlAccountSource`, `TomlRuleSource` |
| `orderguard/infra/clock.py` | `SystemClock` |
| `orderguard/app/cli.py` | `main()` |
| `orderguard/testing/__init__.py` | fakes and builders |

## Data

No storage. Two input files, both TOML, both synthetic.

**Rule configuration** (`config/orderguard.toml`, written at gate 2 with the brief's defaults; owner-approved behavior configuration, frozen for coding agents):

```toml
[limits]
max_risk_per_order_percent = 1      # of current equity
daily_loss_limit_percent = 5        # of start-of-day equity

[instruments]                       # allowed instruments: pip value in USD per lot
EURUSD = 10.00
GBPUSD = 10.00
USDJPY = 6.50

[trading_window]                    # one weekly closed period
closed_from = "friday 21:00"        # inclusive
closed_until = "sunday 23:00"       # exclusive
timezone = "UTC"                    # IANA name
```

**Account file** (one per account):

```toml
id = "demo-01"
currency = "USD"
equity = 100000.00
start_of_day_equity = 100000.00
realized_loss_today = 1200.00       # non-negative
```

Both files are read with `tomllib.load(..., parse_float=Decimal)`, so no value ever passes through binary floating point. Integers are converted to `Decimal`. Unknown keys are invalid input (they usually mean a typo that would otherwise be silently ignored); the detail session wrote this into REQ-CLI-008 and REQ-CLI-009 (proposal, Q13).

**Domain types** (frozen dataclasses, all money and sizes `Decimal`):

- `Account(id: str, currency: str, equity: Decimal, start_of_day_equity: Decimal, realized_loss_today: Decimal)`
- `Order(instrument: str, side: Side, lots: Decimal, stop_loss_pips: Decimal | None)`
- `Reason(code: ReasonCode, message: str)`; `ReasonCode` is a `StrEnum` with the five codes.
- `Decision(accepted: bool, reasons: tuple[Reason, ...])`; `decision` text is `ACCEPT` or `REJECT`.
- `RuleConfig(max_risk_per_order_percent, daily_loss_limit_percent, instruments: Mapping[str, Decimal], trading_window: TradingWindow)`

**Rule evaluation** in `check()`, in this order, each appending at most one reason:

1. `STOP_LOSS_REQUIRED`: `stop_loss_pips` is `None` or `0`.
2. `INSTRUMENT_NOT_ALLOWED`: `instrument` not a key of `instruments` (exact match).
3. `OUTSIDE_TRADING_WINDOW`: `at` converted to the configured zone falls in `[closed_from, closed_until)` on the weekly cycle (handles wrap over the end of the week).
4. `DAILY_LOSS_LIMIT_REACHED`: `realized_loss_today >= start_of_day_equity * daily_loss_limit_percent / 100`.
5. `RISK_PER_TRADE_EXCEEDED`: only if rules 1 and 2 passed; `lots * stop_loss_pips * pip_value > equity * max_risk_per_order_percent / 100`.

Comparisons use exact decimals; only messages round to two decimals, half up (Q10).

## Interfaces

**Library (test-facing interface of area `RULES`):**

```python
orderguard.domain.check(account: Account, order: Order, at: datetime, rules: RuleConfig) -> Decision
```

`at` must be timezone-aware (a naive datetime raises `ValueError`). The function is pure and deterministic. The domain types are importable from `orderguard.domain`. `orderguard.testing` provides `default_rules()` (the brief's defaults, built in memory, identical in value to `config/orderguard.toml`) and `demo_account(**overrides)`.

**Use case:**

```python
orderguard.usecases.check_order(order: Order, accounts: AccountSource, rules: RuleSource,
                                clock: Clock, at: datetime | None = None) -> Decision
```

**CLI (test-facing interface of area `CLI`):** `orderguard.app.cli.main(argv: list[str] | None = None, *, clock: Clock | None = None) -> int`.

```
orderguard check --account PATH --instrument SYMBOL --side {buy,sell} --lots DECIMAL
                 [--stop-loss-pips DECIMAL] [--at ISO8601] [--config PATH] [--json]
orderguard --version
```

- Text output on stdout: `ACCEPT`, or `REJECT` followed by one line per reason: two spaces, code, two spaces, message.
- JSON output on stdout: `{"decision": "ACCEPT" | "REJECT", "reasons": [{"code": ..., "message": ...}]}`, one line, reasons in rule order.
- Invalid input: an error message containing `error:` on stderr (for example `orderguard: error: <what is wrong>`; argparse's own errors print a usage line first), nothing on stdout, exit 2. argparse's own errors (unknown option, missing required option, no command) already exit 2; `main()` returns 2 instead of letting `SystemExit` escape and prints nothing on stdout.
- Exit codes: 0 ACCEPT, 1 REJECT, 2 invalid input.
- `--version`: prints `orderguard <version>` from `importlib.metadata.version("orderguard")`, exit 0.

Acceptance tests call `main([...])` in process and capture stdout and stderr with pytest's `capsys`. They never start a subprocess and always pass `--at` (or a fixed clock through `orderguard.testing` for the default-time requirement).

For the default request time (REQ-CLI-004 without `--at`), the acceptance test replaces the clock: `main()` accepts an optional keyword `clock: Clock | None = None` used only for tests, and `orderguard.testing.FixedClock` implements it (`specs/cli.md`, "Interface details").

**Acceptance tests and static checks.** Each acceptance test file belongs to one feature and imports only names that exist once that feature and its dependencies are built, so `verify_feature.py` collects it cleanly. Because pyright and ruff run on the whole repository during every verification, each file starts with `# pyright: reportMissingImports=false, reportAttributeAccessIssue=false` (imports of later features do not fail earlier verifications) and `# isort: skip_file` (ruff would otherwise sort `orderguard.*` imports differently before and after the module exists, and coding agents cannot edit the frozen files).

**Feature order.** F001 (domain, first two rules) > F002 (daily loss, risk) > F003 (trading window, order) > F004 (CLI path end to end) > F005, F006, F007 (JSON and version, invalid options, invalid files; independent of each other).

## Migration

None. The product has no earlier version, no data and no users.

## Rollout and rollback

- Rollout: the change branch is merged into `main` after gate 2 and the coding loop; `uv sync` installs the console script once the owner has added `[project.scripts]` (Q6).
- Verification: every acceptance test green, `check_all.py` green, and the owner runs the two CLI examples of the brief by hand.
- Rollback: revert the merge commit. Nothing persists outside the repository, so there is nothing else to undo.
