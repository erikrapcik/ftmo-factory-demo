# Brief for 0001-orderguard-v1

The owner's request, as given to `change.py new`.

# orderguard: owner brief for change 0001

Input material from the owner for the planner. This brief says what the product must do and gives examples. It does not decide architecture or file layout: the planner proposes those in the proposal, the design and an ADR, and the owner approves them at gate 1.

All data in this brief and in the product is synthetic. No real trading rules, limits, accounts or instruments of any company.

## 1. What orderguard is

orderguard is a pre-trade check. Before a trader sends an order, orderguard looks at the proposed order and the state of the trader's account, applies a small set of configurable risk rules, and answers ACCEPT or REJECT. A rejection lists every rule that was broken, each with a stable, machine-readable reason code and a short human-readable explanation.

orderguard does not trade, does not connect to a broker, does not use market data and does not use an LLM. It is a library with a command line interface.

## 2. Concepts

| Term | Meaning in orderguard |
|---|---|
| Account | Synthetic trading account. Fields: id, currency (always USD in v1), equity, start-of-day equity, realized loss today (a non-negative amount). |
| Order | Proposed trade. Fields: instrument, side (buy or sell), size in lots, stop loss distance in pips (optional), time of the request. |
| Instrument | Tradable symbol, for example EURUSD. Each allowed instrument has a fixed pip value in USD per lot, from configuration. |
| Pip value | How many USD one pip of price movement is worth for one lot. Fixed per instrument in configuration, never read from a market. |
| Stop loss | Distance in pips at which the trade would be closed with a loss. |
| Risk of an order | lots x stop loss pips x pip value. The loss in USD if the stop loss is hit. |

Money is computed with decimal arithmetic, never binary floating point, so boundaries behave exactly as written below. Amounts are shown with two decimals.

## 3. Configuration (synthetic defaults)

All limits come from configuration (TOML), never from code:

| Setting | Default |
|---|---|
| Maximum risk per order | 1 % of equity |
| Daily loss limit | 5 % of start-of-day equity |
| Allowed instruments and pip values | EURUSD 10.00, GBPUSD 10.00, USDJPY 6.50 (USD per lot) |
| Trading window closed | from Friday 21:00 to Sunday 23:00 |
| Time zone of the window | UTC |

## 4. Rules for change 0001

Each rule has its own reason code. Examples use this synthetic account unless stated otherwise:

`demo-01`: currency USD, equity 100,000.00, start-of-day equity 100,000.00, realized loss today 1,200.00. Request time Wednesday 2026-12-02 10:00 UTC.

### Rule 1: stop loss is required (`STOP_LOSS_REQUIRED`)

Every order must have a stop loss distance greater than zero.

| Order | Result |
|---|---|
| EURUSD buy 2 lots, stop loss 30 pips | ACCEPT |
| EURUSD buy 2 lots, no stop loss | REJECT `STOP_LOSS_REQUIRED` |
| EURUSD buy 2 lots, stop loss 0 pips | REJECT `STOP_LOSS_REQUIRED` |

Without a stop loss the risk of the order cannot be computed, so rule 2 is not evaluated for that order.

### Rule 2: risk per order (`RISK_PER_TRADE_EXCEEDED`)

The risk of the order must not exceed the maximum risk per order. With equity 100,000.00 the limit is 1,000.00 USD.

| Order | Risk | Result |
|---|---|---|
| EURUSD buy 2 lots, stop loss 30 pips | 2 x 30 x 10.00 = 600.00 | ACCEPT |
| EURUSD buy 5 lots, stop loss 20 pips | 5 x 20 x 10.00 = 1,000.00 | ACCEPT (equal to the limit is allowed) |
| EURUSD buy 5 lots, stop loss 30 pips | 5 x 30 x 10.00 = 1,500.00 | REJECT `RISK_PER_TRADE_EXCEEDED` |
| USDJPY sell 4 lots, stop loss 40 pips | 4 x 40 x 6.50 = 1,040.00 | REJECT `RISK_PER_TRADE_EXCEEDED` |

The explanation states the risk and the limit, for example `risk 1500.00 USD exceeds limit 1000.00 USD`.

If the instrument is not allowed (rule 4), its pip value is unknown and rule 2 is not evaluated.

### Rule 3: daily loss limit (`DAILY_LOSS_LIMIT_REACHED`)

When the realized loss today has reached the daily loss limit, every new order is rejected. With start-of-day equity 100,000.00 the limit is 5,000.00 USD.

| Realized loss today | Order | Result |
|---|---|---|
| 1,200.00 | EURUSD buy 2 lots, stop loss 30 pips | ACCEPT |
| 4,999.99 | EURUSD buy 2 lots, stop loss 30 pips | ACCEPT |
| 5,000.00 | EURUSD buy 2 lots, stop loss 30 pips | REJECT `DAILY_LOSS_LIMIT_REACHED` |
| 6,100.00 | EURUSD buy 0.1 lots, stop loss 10 pips | REJECT `DAILY_LOSS_LIMIT_REACHED` |

In change 0001 the rule looks only at the realized loss. Losses of open positions are out of scope (see section 7).

### Rule 4: allowed instruments (`INSTRUMENT_NOT_ALLOWED`)

Only instruments listed in configuration may be traded.

| Order | Result |
|---|---|
| GBPUSD buy 1 lot, stop loss 25 pips | ACCEPT |
| BTCUSD buy 1 lot, stop loss 25 pips | REJECT `INSTRUMENT_NOT_ALLOWED` |

### Rule 5: trading window (`OUTSIDE_TRADING_WINDOW`)

No new orders while the trading window is closed: from Friday 21:00 (inclusive) to Sunday 23:00 (exclusive), in the configured time zone.

| Request time (UTC) | Result for EURUSD buy 2 lots, stop loss 30 pips |
|---|---|
| Friday 2026-12-04 20:59 | ACCEPT |
| Friday 2026-12-04 21:00 | REJECT `OUTSIDE_TRADING_WINDOW` |
| Saturday 2026-12-05 12:00 | REJECT `OUTSIDE_TRADING_WINDOW` |
| Sunday 2026-12-06 22:59 | REJECT `OUTSIDE_TRADING_WINDOW` |
| Sunday 2026-12-06 23:00 | ACCEPT |

### Several broken rules

All broken rules are reported, always in this order: `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW`, `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED`.

| Situation | Result |
|---|---|
| BTCUSD, no stop loss, Saturday 12:00 | REJECT `STOP_LOSS_REQUIRED`, `INSTRUMENT_NOT_ALLOWED`, `OUTSIDE_TRADING_WINDOW` |
| EURUSD 5 lots, stop loss 30 pips, realized loss 5,000.00 | REJECT `DAILY_LOSS_LIMIT_REACHED`, `RISK_PER_TRADE_EXCEEDED` |

## 5. Command line

The account comes from a TOML file; the request time defaults to the current time and can be given explicitly (tests always give it).

```
$ orderguard check --account fixtures/accounts/demo-01.toml \
    --instrument EURUSD --side buy --lots 2 --stop-loss-pips 30 \
    --at 2026-12-02T10:00:00Z
ACCEPT

$ orderguard check --account fixtures/accounts/demo-01.toml \
    --instrument EURUSD --side buy --lots 5 --stop-loss-pips 30 \
    --at 2026-12-02T10:00:00Z
REJECT
  RISK_PER_TRADE_EXCEEDED  risk 1500.00 USD exceeds limit 1000.00 USD
```

- Exit code 0 for ACCEPT, 1 for REJECT, 2 for invalid input (missing file, unknown option, negative lots, malformed time). Invalid input never produces ACCEPT or REJECT.
- `--json` prints the decision as JSON: `{"decision": "REJECT", "reasons": [{"code": "...", "message": "..."}]}`, reasons in the order of section 4.
- `orderguard --version` prints the version.

The library exposes the same check as a function that takes an account, an order and a time and returns the decision with its reasons.

## 6. Owner's architecture suggestion (the planner decides, the owner approves)

A small layered structure fits: a pure domain with the rules and money arithmetic (standard library only), use cases that load configuration and run the check, an app layer with the CLI as composition root, and adapters in infra for reading TOML files and the real clock. No LLM. The planner proposes the final architecture in an ADR and declares it in `config/architecture.toml`.

## 7. Out of scope for change 0001

- Losses of open positions (floating profit and loss). Planned as change 0002, which modifies rule 3.
- Real market data, live pip values, currency conversion, accounts in other currencies.
- Persistence, history of decisions, a server or API.
- Any broker integration or sending of orders.
- An LLM.

## 8. Acceptance

The change is done when every example in section 4 and section 5 is an acceptance test that passes, the CLI behaves as in section 5, and all checks of the harness are green.
