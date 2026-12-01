---
area: CLI
title: Command line interface
status: active
last_change: 0001-orderguard-v1
---

# CLI: command line interface

`orderguard check` reads a synthetic account from a TOML file, takes the order from command line options, reads the rule configuration from a TOML file, runs the check of area RULES and prints the decision. Invalid input never produces ACCEPT or REJECT.

```
orderguard check --account PATH --instrument SYMBOL --side {buy,sell} --lots DECIMAL
                 [--stop-loss-pips DECIMAL] [--at ISO8601] [--config PATH] [--json]
orderguard --version
```

- `--lots` and `--stop-loss-pips`: a decimal number such as `2`, `0.1` or `12.345`. `NaN` and `Infinity` (in any spelling) are not numbers. Other spellings that Python's `decimal.Decimal` accepts (exponent notation such as `1e2`, underscores, surrounding spaces) MAY be accepted.
- `--stop-loss-pips` omitted means the order has no stop loss.
- `--at`: the request time, an ISO 8601 date and time with an explicit UTC offset (`Z`, `+HH:MM` or `-HH:MM`), for example `2026-12-02T10:00:00Z` or `2026-12-04T22:00:00+01:00`. Other ISO 8601 forms that carry a UTC offset (for example `+0100` or the basic format `20261202T100000Z`) MAY be accepted.
- `orderguard` without a command is invalid input (REQ-CLI-005). `--help` MAY be offered (help text on stdout, exit code 0); it is not specified further.
- `--config`: the rule configuration file; default `config/orderguard.toml` relative to the current working directory.
- `--json`: print the decision as JSON instead of text.
- Exit codes: 0 ACCEPT, 1 REJECT, 2 invalid input.
- Invalid input: an error message that contains `error:` on stderr, nothing on stdout.

Scenarios use the account file `demo-01.toml` (account demo-01: id `demo-01`, currency USD, equity 100000.00, start-of-day equity 100000.00, realized loss today 1200.00), the default rule configuration in `config/orderguard.toml` (area RULES) and `--at 2026-12-02T10:00:00Z` (Wednesday), unless they say otherwise. "The accepted order" is `--instrument EURUSD --side buy --lots 2 --stop-loss-pips 30`.

## Test-facing interface
- `orderguard.app.cli.main`
- `orderguard.testing` (all public names; this area uses `FixedClock`)

## Interface details

- `main(argv: list[str] | None = None, *, clock: Clock | None = None) -> int`: runs the command line with `argv` (`sys.argv[1:]` when `None`), writes to `sys.stdout` and `sys.stderr`, and returns the exit code. It never raises `SystemExit`, also not for `--version` or for errors found while parsing options. `clock` replaces the system clock as the source of the current time (used by tests); `Clock` is the clock port of `orderguard.domain`. The console script `orderguard` (declared in `pyproject.toml`) calls `main()`.
- `orderguard.testing.FixedClock(at: datetime)`: a clock whose current time is always `at` (a timezone-aware `datetime`).

## Account file format

A TOML file with exactly these keys, no tables and no other keys:

```toml
id = "demo-01"                    # non-empty string
currency = "USD"                  # string, must be USD
equity = 100000.00                # number, zero or more
start_of_day_equity = 100000.00   # number, more than zero
realized_loss_today = 1200.00     # number, zero or more
```

A number is a TOML integer or float; its value is taken exactly as written in decimal (`0.1` is exactly one tenth), never through binary floating point. Strings, booleans and other types are not numbers.

## Rule configuration format

A TOML file with exactly these three tables and no other top-level keys (the shipped file is `config/orderguard.toml`):

```toml
[limits]                          # exactly these two keys
max_risk_per_order_percent = 1    # number, more than zero, percent of equity
daily_loss_limit_percent = 5      # number, more than zero, percent of start-of-day equity

[instruments]                     # allowed instruments: name = pip value in USD per lot
EURUSD = 10.00                    # number, more than zero; the table may be empty
GBPUSD = 10.00
USDJPY = 6.50

[trading_window]                  # exactly these three keys
closed_from = "friday 21:00"      # weekly time, inclusive
closed_until = "sunday 23:00"     # weekly time, exclusive, different from closed_from
timezone = "UTC"                  # IANA time zone name known to the system
```

Numbers as in the account file format. A weekly time is a lowercase English weekday name (`monday` to `sunday`), one space, and a 24-hour time `HH:MM` with two-digit hours `00` to `23` and minutes `00` to `59`.

### REQ-CLI-001: Text output and exit code
`orderguard check` SHALL print `ACCEPT` and exit with code 0 when the check accepts the order, and print `REJECT` followed by one line per reason and exit with code 1 when the check rejects it.

Each reason line is two spaces, the reason code, two spaces and the message, in the order of REQ-RULES-007. Nothing else is printed on stdout, and nothing on stderr.

#### Scenario: accepted order
- GIVEN the account file demo-01.toml and the current working directory holding the shipped `config/orderguard.toml`
- WHEN the user runs `orderguard check --account demo-01.toml --instrument EURUSD --side buy --lots 2 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z`
- THEN stdout is exactly `ACCEPT` and a newline
- AND the exit code is 0

#### Scenario: rejected order
- GIVEN the account file demo-01.toml
- WHEN the user runs `orderguard check --account demo-01.toml --instrument EURUSD --side buy --lots 5 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z`
- THEN stdout is exactly the two lines `REJECT` and `  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD`
- AND the exit code is 1

#### Scenario: several reasons
- GIVEN the account file demo-02.toml (id `demo-02`, otherwise like demo-01 but with realized loss today 5000.00)
- WHEN the user checks EURUSD buy 5 lots, stop loss 30 pips at 2026-12-02T10:00:00Z
- THEN stdout is exactly the three lines `REJECT`, `  DAILY_LOSS_LIMIT_REACHED  realized loss today 5000.00 USD reached daily limit 5000.00 USD` and `  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD`
- AND the exit code is 1

### REQ-CLI-002: JSON output
With `--json`, `orderguard check` SHALL print the decision as one line of JSON, `{"decision": "<ACCEPT or REJECT>", "reasons": [{"code": "<code>", "message": "<message>"}, ...]}` with the reasons in the order of REQ-RULES-007, and exit with the same code as without `--json`.

The keys appear in the order shown, separated by `, ` and `: ` as in the examples; the line ends with a newline. An accepted order has an empty list of reasons.

#### Scenario: rejected order as JSON
- GIVEN the account file demo-01.toml
- WHEN the user checks EURUSD buy 5 lots, stop loss 30 pips at 2026-12-02T10:00:00Z with `--json`
- THEN stdout is exactly `{"decision": "REJECT", "reasons": [{"code": "RISK_PER_TRADE_EXCEEDED", "message": "risk 1500.00 USD exceeds limit 1000.00 USD"}]}` and a newline
- AND the exit code is 1

#### Scenario: accepted order as JSON
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--json`
- THEN stdout is exactly `{"decision": "ACCEPT", "reasons": []}` and a newline
- AND the exit code is 0

#### Scenario: several reasons as JSON
- GIVEN the account file demo-02.toml (realized loss today 5000.00)
- WHEN the user checks EURUSD buy 5 lots, stop loss 30 pips at 2026-12-02T10:00:00Z with `--json`
- THEN the JSON reasons are `DAILY_LOSS_LIMIT_REACHED` and `RISK_PER_TRADE_EXCEEDED`, in this order, each with its message
- AND the exit code is 1

### REQ-CLI-003: Account file
`orderguard check` SHALL read the account from the TOML file given with `--account`, in the account file format of this area.

#### Scenario: account values come from the file
- GIVEN an account file with equity 50000.00, start-of-day equity 100000.00 and realized loss today 0
- WHEN the user checks the accepted order
- THEN stdout is exactly `REJECT` and `  RISK_PER_TRADE_EXCEEDED  risk 600.00 USD exceeds limit 500.00 USD`
- AND the exit code is 1

#### Scenario: integer amounts
- GIVEN an account file whose amounts are TOML integers: equity 100000, start-of-day equity 100000, realized loss today 0
- WHEN the user checks EURUSD buy 5 lots, stop loss 20 pips (risk equal to the limit 1000.00)
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

#### Scenario: decimal amounts are exact
- GIVEN an account file with equity 300.00, start-of-day equity 300.00 and realized loss today 0.00 (risk limit 3.00)
- WHEN the user checks EURUSD buy 0.1 lots, stop loss 3 pips (risk exactly 3.00)
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

#### Scenario: file amounts binary floating point cannot represent
- GIVEN an account file with equity 100000.00, start-of-day equity 6.00 and realized loss today 0.3 (daily loss limit exactly 0.30; read through binary floating point, 0.3 would be slightly less)
- WHEN the user checks the accepted order
- THEN stdout is exactly `REJECT` and `  DAILY_LOSS_LIMIT_REACHED  realized loss today 0.30 USD reached daily limit 0.30 USD`
- AND the exit code is 1

### REQ-CLI-004: Request time
`orderguard check` SHALL use the time given with `--at` as the request time, and the current time of the clock when `--at` is not given.

#### Scenario: explicit time in the closed period
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at 2026-12-05T12:00:00Z` (Saturday)
- THEN stdout is exactly `REJECT` and `  OUTSIDE_TRADING_WINDOW  trading window is closed from Friday 21:00 to Sunday 23:00 UTC`
- AND the exit code is 1

#### Scenario: explicit time with an offset inside the period
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at 2026-12-04T22:00:00+01:00` (Friday 21:00 UTC)
- THEN the first line of stdout is `REJECT` and the reason is `OUTSIDE_TRADING_WINDOW`
- AND the exit code is 1

#### Scenario: explicit time with an offset outside the period
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at 2026-12-04T21:59:00+01:00` (Friday 20:59 UTC)
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

#### Scenario: explicit time with a negative offset
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at 2026-12-04T16:00:00-05:00` (Friday 21:00 UTC)
- THEN the first line of stdout is `REJECT` and the reason is `OUTSIDE_TRADING_WINDOW`
- AND the exit code is 1

#### Scenario: current time in the closed period
- GIVEN the account file demo-01.toml and a clock whose current time is Saturday 2026-12-05 12:00 UTC
- WHEN the user checks the accepted order without `--at`
- THEN the reason is `OUTSIDE_TRADING_WINDOW`
- AND the exit code is 1

#### Scenario: current time on a weekday
- GIVEN the account file demo-01.toml and a clock whose current time is Wednesday 2026-12-02 10:00 UTC
- WHEN the user checks the accepted order without `--at`
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

### REQ-CLI-005: Invalid command line
`orderguard check` SHALL treat invalid command line input as invalid input, printing an error message that contains `error:` on stderr, nothing on stdout, and exiting with code 2.

Invalid command line input is: no command; an unknown option; a missing required option (`--account`, `--instrument`, `--side`, `--lots`); `--side` other than exactly `buy` or `sell`; `--lots` that is not a finite decimal number or not more than zero; `--stop-loss-pips` that is not a finite decimal number or less than zero; `--at` that is not an ISO 8601 date and time or has no UTC offset. A stop loss of zero is valid input and gives `STOP_LOSS_REQUIRED` (REQ-RULES-002). `--json` does not change the handling of invalid input.

#### Scenario: no command
- GIVEN any working directory
- WHEN the user runs `orderguard` without arguments
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: unknown option
- GIVEN the account file demo-01.toml
- WHEN the user runs the accepted order with the additional option `--colour red`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: missing instrument
- GIVEN the account file demo-01.toml
- WHEN the user runs `orderguard check` with `--account`, `--side buy`, `--lots 2`, `--stop-loss-pips 30` and `--at`, but without `--instrument`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: side not buy or sell
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--side hold`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: zero lots
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--lots 0`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: negative lots
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--lots -1`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: lots not a number
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--lots abc`, `--lots NaN` or `--lots Infinity`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: negative stop loss
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--stop-loss-pips -5`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: stop loss not a number
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--stop-loss-pips ten` or `--stop-loss-pips NaN`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: malformed time
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at yesterday`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: time without offset
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--at 2026-12-02T10:00:00`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: invalid input with json
- GIVEN the account file demo-01.toml
- WHEN the user checks the accepted order with `--lots -1 --json`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

### REQ-CLI-006: Version
`orderguard --version` SHALL print `orderguard <version>`, where `<version>` is the version of the installed package, and exit with code 0.

#### Scenario: version
- GIVEN the installed package orderguard
- WHEN the user runs `orderguard --version`
- THEN stdout is exactly `orderguard `, the version from the package metadata and a newline
- AND the exit code is 0

### REQ-CLI-007: Rule configuration file
`orderguard check` SHALL read the rule configuration from the TOML file given with `--config`, or from `config/orderguard.toml` relative to the current working directory when `--config` is not given.

#### Scenario: default configuration location
- GIVEN a current working directory whose `config/orderguard.toml` sets `max_risk_per_order_percent` 2 and otherwise the default values
- WHEN the user checks EURUSD buy 5 lots, stop loss 30 pips (risk 1500.00) without `--config`
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

#### Scenario: explicit configuration file
- GIVEN the current working directory holding the shipped `config/orderguard.toml` and another configuration file that sets `max_risk_per_order_percent` 2
- WHEN the user checks EURUSD buy 5 lots, stop loss 30 pips with `--config` naming the other file
- THEN stdout is exactly `ACCEPT`
- AND the exit code is 0

#### Scenario: shipped configuration holds the defaults
- GIVEN the current working directory holding the shipped `config/orderguard.toml`
- WHEN the user checks USDJPY sell 4 lots, stop loss 40 pips, BTCUSD buy 1 lot, stop loss 25 pips, and the accepted order at 2026-12-04T21:00:00Z, each without `--config`
- THEN the reason lines are `  RISK_PER_TRADE_EXCEEDED  risk 1040.00 USD exceeds limit 1000.00 USD`, `  INSTRUMENT_NOT_ALLOWED  instrument BTCUSD is not allowed` and `  OUTSIDE_TRADING_WINDOW  trading window is closed from Friday 21:00 to Sunday 23:00 UTC`
- AND each exit code is 1
- AND GBPUSD buy 10 lots, stop loss 10 pips (risk 1000.00 at pip value 10.00) is accepted with exit code 0

### REQ-CLI-008: Invalid account file
`orderguard check` SHALL treat an account file that is missing, is not valid TOML or does not follow the account file format as invalid input, printing an error message that contains `error:` on stderr, nothing on stdout, and exiting with code 2.

#### Scenario: missing account file
- GIVEN no file at the path given with `--account`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: account file not toml
- GIVEN an account file containing `this is not toml = = =`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: account field missing
- GIVEN an account file without `realized_loss_today`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: unknown account field
- GIVEN an account file with the additional key `leverage = 30`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: amount not a number
- GIVEN an account file with `equity = "100000.00"` (a string)
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: currency not usd
- GIVEN an account file with `currency = "EUR"`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: negative equity
- GIVEN an account file with `equity = -1.00`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: zero start of day equity
- GIVEN an account file with `start_of_day_equity = 0`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: negative realized loss
- GIVEN an account file with `realized_loss_today = -10.00`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: empty account id
- GIVEN an account file with `id = ""`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

### REQ-CLI-009: Invalid rule configuration
`orderguard check` SHALL treat a rule configuration file that is missing, is not valid TOML or does not follow the rule configuration format as invalid input, printing an error message that contains `error:` on stderr, nothing on stdout, and exiting with code 2.

#### Scenario: missing configuration file
- GIVEN no file at the path given with `--config`
- WHEN the user checks the accepted order
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: no configuration at the default location
- GIVEN a current working directory without `config/orderguard.toml`
- WHEN the user checks the accepted order without `--config`
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: configuration not toml
- GIVEN a configuration file containing `[limits`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: configuration key missing
- GIVEN a configuration file without `daily_loss_limit_percent`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: unknown configuration key
- GIVEN a configuration file with the additional key `max_lots = 10` in `[limits]`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: percentage not more than zero
- GIVEN a configuration file with `max_risk_per_order_percent = 0`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: negative pip value
- GIVEN a configuration file with `USDJPY = -6.50`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: malformed weekly time
- GIVEN a configuration file with `closed_from = "fri 21:00"`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: unknown time zone
- GIVEN a configuration file with `timezone = "Mars/Olympus_Mons"`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2

#### Scenario: empty instruments table is valid
- GIVEN a configuration file whose `[instruments]` table is empty
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is exactly `REJECT` and `  INSTRUMENT_NOT_ALLOWED  instrument EURUSD is not allowed`
- AND the exit code is 1

#### Scenario: empty closed period
- GIVEN a configuration file with `closed_from = "friday 21:00"` and `closed_until = "friday 21:00"`
- WHEN the user checks the accepted order with `--config` naming it
- THEN stdout is empty, stderr contains `error:`
- AND the exit code is 2
