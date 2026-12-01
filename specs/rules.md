---
area: RULES
title: Pre-trade risk rules
status: active
last_change: 0001-orderguard-v1
---

# RULES: pre-trade risk rules

The check looks at a proposed order, the state of a synthetic account, the request time and the rule configuration, and answers ACCEPT or REJECT. A rejection lists every broken rule as a reason with a stable code and a short message.

Terms (owner's brief of change 0001, section 2):

- **Risk of an order**: lots x stop loss pips x the instrument's configured pip value (USD per lot).
- **Risk limit**: the account's equity x `max_risk_per_order_percent` / 100.
- **Daily loss limit**: the account's start-of-day equity x `daily_loss_limit_percent` / 100.
- **Displayed amount**: an amount rounded to two decimals, half up, without thousands separator, for example `1500.00` or `123.46`. Messages always write the currency as `USD` (every account is in USD).
- **Displayed weekday**: the English weekday name with a capital first letter, for example `Friday`.

The default rule configuration is the brief's (section 3): maximum risk per order 1 % of equity, daily loss limit 5 % of start-of-day equity, instruments EURUSD 10.00, GBPUSD 10.00 and USDJPY 6.50 USD per lot, trading window closed from friday 21:00 to sunday 23:00 in time zone UTC. It is `config/orderguard.toml` and, in memory, `orderguard.testing.default_rules()`.

Unless a scenario says otherwise, scenarios use the default rule configuration and the synthetic account **demo-01**: currency USD, equity 100000.00, start-of-day equity 100000.00, realized loss today 1200.00, and the request time Wednesday 2026-12-02 10:00 UTC. "EURUSD buy 2 lots, stop loss 30 pips" means instrument EURUSD, side buy, 2 lots, stop loss distance 30 pips.

The check assumes valid input values. Validation of user input (positive lots, non-negative stop loss, account values, configuration values) happens when the input is read: REQ-CLI-005, REQ-CLI-008 and REQ-CLI-009. The behavior of the check for invalid values is not specified.

## Test-facing interface
- `orderguard.domain` (module): `check`, `Account`, `Order`, `Side`, `Decision`, `Reason`, `ReasonCode`, `RuleConfig`
- `orderguard.testing` (all public names; this area uses `demo_account` and `default_rules`)

## Interface details

- `check(account: Account, order: Order, at: datetime, rules: RuleConfig) -> Decision`: pure and deterministic; `at` is the request time.
- `Side`: `enum.StrEnum` with members `BUY = "buy"` and `SELL = "sell"`.
- `Order(instrument: str, side: Side, lots: Decimal, stop_loss_pips: Decimal | None)`: frozen dataclass; `None` means no stop loss.
- `Account(id: str, currency: str, equity: Decimal, start_of_day_equity: Decimal, realized_loss_today: Decimal)`: frozen dataclass.
- `ReasonCode`: `enum.StrEnum` with the five members `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`; each value equals its name.
- `Reason(code: ReasonCode, message: str)`: frozen dataclass.
- `Decision(accepted: bool, reasons: tuple[Reason, ...])`: frozen dataclass. ACCEPT is `accepted` true with no reasons; REJECT is `accepted` false with at least one reason.
- `RuleConfig`: the rule configuration. Its fields are not part of the test-facing interface; acceptance tests obtain it from `default_rules`.
- `orderguard.testing.demo_account(**overrides: Any) -> Account`: account demo-01 (values above); a keyword argument named like an `Account` field replaces that value.
- `orderguard.testing.default_rules(**overrides: Any) -> RuleConfig`: the default rule configuration. Keyword arguments replace a value: `max_risk_per_order_percent: Decimal`, `daily_loss_limit_percent: Decimal`, `instruments: Mapping[str, Decimal]` (replaces the whole set of allowed instruments), `closed_from: str`, `closed_until: str` (written like in the configuration file, for example `"friday 21:00"`), `timezone: str` (IANA name).

### REQ-RULES-001: Decision
The check SHALL return ACCEPT with no reasons when the order breaks no rule, and REJECT with one reason (code and message) per broken rule otherwise.

#### Scenario: order within all limits
- GIVEN account demo-01 and the default rule configuration
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked on Wednesday 2026-12-02 10:00 UTC
- THEN the decision is ACCEPT
- AND it has no reasons

#### Scenario: sell order within all limits
- GIVEN account demo-01 and the default rule configuration
- WHEN the order USDJPY sell 2 lots, stop loss 40 pips is checked on Wednesday 2026-12-02 10:00 UTC
- THEN the decision is ACCEPT

#### Scenario: rejection carries code and message
- GIVEN account demo-01 and the default rule configuration
- WHEN the order EURUSD buy 2 lots without stop loss is checked on Wednesday 2026-12-02 10:00 UTC
- THEN the decision is REJECT
- AND its only reason has the code `STOP_LOSS_REQUIRED` and the message `stop loss is required`

### REQ-RULES-002: Stop loss required
The check SHALL report `STOP_LOSS_REQUIRED` with the message `stop loss is required` when the order has no stop loss distance or a stop loss distance of zero.

#### Scenario: stop loss of 30 pips
- GIVEN account demo-01
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN the decision is ACCEPT

#### Scenario: no stop loss
- GIVEN account demo-01
- WHEN the order EURUSD buy 2 lots without stop loss is checked
- THEN the decision is REJECT with exactly the reason `STOP_LOSS_REQUIRED`

#### Scenario: zero stop loss
- GIVEN account demo-01
- WHEN the order EURUSD buy 2 lots, stop loss 0 pips is checked
- THEN the decision is REJECT with exactly the reason `STOP_LOSS_REQUIRED`

### REQ-RULES-003: Allowed instruments
The check SHALL report `INSTRUMENT_NOT_ALLOWED` with the message `instrument <instrument> is not allowed` when the order's instrument is not one of the configured instruments, compared exactly and case-sensitively.

`<instrument>` is the instrument of the order as given.

#### Scenario: allowed instrument
- GIVEN account demo-01
- WHEN the order GBPUSD buy 1 lot, stop loss 25 pips is checked
- THEN the decision is ACCEPT

#### Scenario: instrument not configured
- GIVEN account demo-01
- WHEN the order BTCUSD buy 1 lot, stop loss 25 pips is checked
- THEN the decision is REJECT
- AND its only reason has the code `INSTRUMENT_NOT_ALLOWED` and the message `instrument BTCUSD is not allowed`

#### Scenario: instrument in lower case
- GIVEN account demo-01 and the configured instrument EURUSD
- WHEN the order eurusd buy 2 lots, stop loss 30 pips is checked
- THEN the decision is REJECT
- AND its only reason has the code `INSTRUMENT_NOT_ALLOWED` and the message `instrument eurusd is not allowed`

### REQ-RULES-004: Trading window
The check SHALL report `OUTSIDE_TRADING_WINDOW` when the request time, converted to the configured time zone, lies in the weekly closed period from `closed_from` (inclusive) to `closed_until` (exclusive).

The message is `trading window is closed from <weekday> <HH:MM> to <weekday> <HH:MM> <time zone>`, with displayed weekdays, the times as configured and the configured time zone name; with the default configuration: `trading window is closed from Friday 21:00 to Sunday 23:00 UTC`. The request time may carry any UTC offset. The closed period may wrap over the end of the week (for example from sunday 22:00 to monday 01:00).

#### Scenario: friday before the close
- GIVEN account demo-01 and the default trading window
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked on Friday 2026-12-04 20:59 UTC
- THEN the decision is ACCEPT

#### Scenario: friday at the close
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked on Friday 2026-12-04 21:00 UTC
- THEN the decision is REJECT
- AND its only reason has the code `OUTSIDE_TRADING_WINDOW` and the message `trading window is closed from Friday 21:00 to Sunday 23:00 UTC`

#### Scenario: saturday midday
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked on Saturday 2026-12-05 12:00 UTC
- THEN the decision is REJECT with exactly the reason `OUTSIDE_TRADING_WINDOW`

#### Scenario: sunday before the reopen
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked on Sunday 2026-12-06 22:59 UTC
- THEN the decision is REJECT with exactly the reason `OUTSIDE_TRADING_WINDOW`

#### Scenario: sunday at the reopen
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked on Sunday 2026-12-06 23:00 UTC
- THEN the decision is ACCEPT

#### Scenario: request time with an offset inside the period
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked at 2026-12-04 22:00 with offset +01:00 (Friday 21:00 UTC)
- THEN the decision is REJECT with exactly the reason `OUTSIDE_TRADING_WINDOW`

#### Scenario: request time with an offset outside the period
- GIVEN account demo-01 and the default trading window
- WHEN the same order is checked at 2026-12-04 21:59 with offset +01:00 (Friday 20:59 UTC)
- THEN the decision is ACCEPT

#### Scenario: period wrapping over the end of the week
- GIVEN account demo-01 and a trading window closed from sunday 22:00 to monday 01:00 in UTC
- WHEN the same order is checked on Sunday 2026-12-06 21:59, Sunday 22:00, Monday 2026-12-07 00:59, Monday 01:00 and Saturday 2026-12-05 12:00 UTC
- THEN the decisions are ACCEPT, REJECT, REJECT, ACCEPT and ACCEPT
- AND the message of the rejections is `trading window is closed from Sunday 22:00 to Monday 01:00 UTC`

#### Scenario: configured time zone
- GIVEN account demo-01 and a trading window closed from friday 21:00 to sunday 23:00 in time zone Europe/Prague (UTC+01:00 in December)
- WHEN the same order is checked on Friday 2026-12-04 19:59 UTC, Friday 20:00 UTC, Sunday 2026-12-06 21:59 UTC and Sunday 22:00 UTC
- THEN the decisions are ACCEPT, REJECT, REJECT and ACCEPT
- AND the message of the rejections is `trading window is closed from Friday 21:00 to Sunday 23:00 Europe/Prague`

### REQ-RULES-005: Daily loss limit
The check SHALL report `DAILY_LOSS_LIMIT_REACHED` when the account's realized loss today is equal to or greater than the daily loss limit.

The message is `realized loss today <loss> USD reached daily limit <limit> USD`, both displayed amounts. Only the realized loss counts; losses of open positions are out of scope of change 0001.

#### Scenario: loss well below the limit
- GIVEN account demo-01 with realized loss today 1200.00 (daily loss limit 5000.00)
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN the decision is ACCEPT

#### Scenario: loss just below the limit
- GIVEN account demo-01 with realized loss today 4999.99
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN the decision is ACCEPT

#### Scenario: loss equal to the limit
- GIVEN account demo-01 with realized loss today 5000.00
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN the decision is REJECT
- AND its only reason has the code `DAILY_LOSS_LIMIT_REACHED` and the message `realized loss today 5000.00 USD reached daily limit 5000.00 USD`

#### Scenario: loss above the limit
- GIVEN account demo-01 with realized loss today 6100.00
- WHEN the order EURUSD buy 0.1 lots, stop loss 10 pips is checked
- THEN the decision is REJECT
- AND its only reason has the code `DAILY_LOSS_LIMIT_REACHED` and the message `realized loss today 6100.00 USD reached daily limit 5000.00 USD`

### REQ-RULES-006: Risk per order
The check SHALL report `RISK_PER_TRADE_EXCEEDED` when the risk of the order is greater than the risk limit.

The message is `risk <risk> USD exceeds limit <limit> USD`, both displayed amounts. A risk equal to the limit is allowed. The rule is not evaluated, and never reported, when the order has no stop loss or a stop loss of zero (REQ-RULES-002) or when its instrument is not allowed (REQ-RULES-003), because the risk cannot be computed.

#### Scenario: risk below the limit
- GIVEN account demo-01 (risk limit 1000.00)
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked (risk 600.00)
- THEN the decision is ACCEPT

#### Scenario: risk equal to the limit
- GIVEN account demo-01
- WHEN the order EURUSD buy 5 lots, stop loss 20 pips is checked (risk 1000.00)
- THEN the decision is ACCEPT

#### Scenario: risk above the limit
- GIVEN account demo-01
- WHEN the order EURUSD buy 5 lots, stop loss 30 pips is checked (risk 1500.00)
- THEN the decision is REJECT
- AND its only reason has the code `RISK_PER_TRADE_EXCEEDED` and the message `risk 1500.00 USD exceeds limit 1000.00 USD`

#### Scenario: risk above the limit with another pip value
- GIVEN account demo-01
- WHEN the order USDJPY sell 4 lots, stop loss 40 pips is checked (risk 4 x 40 x 6.50 = 1040.00)
- THEN the decision is REJECT
- AND its only reason has the code `RISK_PER_TRADE_EXCEEDED` and the message `risk 1040.00 USD exceeds limit 1000.00 USD`

#### Scenario: no risk check without stop loss
- GIVEN account demo-01
- WHEN the order EURUSD buy 500 lots without stop loss is checked
- THEN the decision is REJECT with exactly the reason `STOP_LOSS_REQUIRED`

#### Scenario: no risk check for an instrument not allowed
- GIVEN account demo-01
- WHEN the order BTCUSD buy 500 lots, stop loss 30 pips is checked
- THEN the decision is REJECT with exactly the reason `INSTRUMENT_NOT_ALLOWED`

### REQ-RULES-007: Order of reasons
The check SHALL list the reasons of a rejection in this fixed order: `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`.

#### Scenario: three broken rules
- GIVEN account demo-01
- WHEN the order BTCUSD buy 1 lot without stop loss is checked on Saturday 2026-12-05 12:00 UTC
- THEN the decision is REJECT with the reasons `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, in this order

#### Scenario: daily loss and risk
- GIVEN account demo-01 with realized loss today 5000.00
- WHEN the order EURUSD buy 5 lots, stop loss 30 pips is checked on Wednesday 2026-12-02 10:00 UTC
- THEN the decision is REJECT with the reasons `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`, in this order

#### Scenario: window, daily loss and risk
- GIVEN account demo-01 with realized loss today 5000.00
- WHEN the order EURUSD buy 5 lots, stop loss 30 pips is checked on Saturday 2026-12-05 12:00 UTC
- THEN the decision is REJECT with the reasons `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`, in this order

#### Scenario: four broken rules
- GIVEN account demo-01 with realized loss today 5000.00
- WHEN the order BTCUSD buy 1 lot without stop loss is checked on Saturday 2026-12-05 12:00 UTC
- THEN the decision is REJECT with the reasons `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, in this order

### REQ-RULES-008: Exact decimal arithmetic
The check SHALL compare risks and losses with their limits using exact decimal values, rounding amounts to two decimals (half up) only for display in messages.

Binary floating point is never used for amounts, lots or pips. A limit with more than two decimals is compared unrounded, so a risk one cent above the displayed limit can be rejected although both display the same amount (owner decision Q10 of change 0001: rejecting a boundary case is safer than letting it pass through rounding).

#### Scenario: boundary that binary floating point would miss
- GIVEN account demo-01 with equity 300.00 (risk limit 3.00)
- WHEN the order EURUSD buy 0.1 lots, stop loss 3 pips is checked (risk exactly 3.00; in binary floating point 0.1 x 3 x 10 is slightly above 3)
- THEN the decision is ACCEPT

#### Scenario: limit with more than two decimals
- GIVEN account demo-01 with equity 12345.67 (risk limit 123.4567)
- WHEN the order EURUSD buy 1 lot, stop loss 12.346 pips is checked (risk 123.46)
- THEN the decision is REJECT
- AND its only reason has the code `RISK_PER_TRADE_EXCEEDED` and the message `risk 123.46 USD exceeds limit 123.46 USD`

#### Scenario: risk just below a limit with more than two decimals
- GIVEN account demo-01 with equity 12345.67 (risk limit 123.4567)
- WHEN the order EURUSD buy 1 lot, stop loss 12.345 pips is checked (risk 123.45)
- THEN the decision is ACCEPT

#### Scenario: half up rounding in messages
- GIVEN account demo-01 with realized loss today 5000.005
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN its only reason has the code `DAILY_LOSS_LIMIT_REACHED` and the message `realized loss today 5000.01 USD reached daily limit 5000.00 USD`

### REQ-RULES-009: Limits from the rule configuration
The check SHALL take every limit (maximum risk per order, daily loss limit, allowed instruments with their pip values, closed trading window and its time zone) from the rule configuration passed to it.

Changing a limit therefore changes the decision without a code change. The trading window part is shown in REQ-RULES-004 (scenarios "period wrapping over the end of the week" and "configured time zone").

#### Scenario: higher risk percentage
- GIVEN account demo-01 and a rule configuration with `max_risk_per_order_percent` 2 (risk limit 2000.00)
- WHEN the order EURUSD buy 5 lots, stop loss 30 pips is checked (risk 1500.00)
- THEN the decision is ACCEPT

#### Scenario: lower risk percentage
- GIVEN account demo-01 and a rule configuration with `max_risk_per_order_percent` 0.5 (risk limit 500.00)
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked (risk 600.00)
- THEN the decision is REJECT
- AND its only reason has the code `RISK_PER_TRADE_EXCEEDED` and the message `risk 600.00 USD exceeds limit 500.00 USD`

#### Scenario: higher daily loss percentage
- GIVEN account demo-01 with realized loss today 5000.00 and a rule configuration with `daily_loss_limit_percent` 10 (daily loss limit 10000.00)
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked
- THEN the decision is ACCEPT

#### Scenario: different pip value
- GIVEN account demo-01 and a rule configuration whose instruments are EURUSD 10.00 and USDJPY 5.00
- WHEN the order USDJPY sell 4 lots, stop loss 40 pips is checked (risk 800.00)
- THEN the decision is ACCEPT

#### Scenario: different instrument list
- GIVEN account demo-01 and a rule configuration whose instruments are EURUSD 10.00 and BTCUSD 1.00
- WHEN the orders BTCUSD buy 1 lot, stop loss 25 pips and GBPUSD buy 1 lot, stop loss 25 pips are checked
- THEN the BTCUSD order is accepted
- AND the GBPUSD order is rejected with exactly the reason `INSTRUMENT_NOT_ALLOWED`

### REQ-RULES-010: Request time with a time zone
The check SHALL raise `ValueError` when the request time carries no time zone information.

A request time without time zone cannot be placed in the trading window's time zone.

#### Scenario: naive request time
- GIVEN account demo-01 and the default rule configuration
- WHEN the order EURUSD buy 2 lots, stop loss 30 pips is checked with the request time 2026-12-02 10:00 without time zone
- THEN `ValueError` is raised
