# 0009. orderguard architecture: pure rule domain, use cases, CLI composition root, infra adapters

- Status: accepted
- Date: 2026-12-01
- Change: 0001-orderguard-v1

## Context

orderguard is a pre-trade check: it applies five configurable risk rules to a proposed order and a synthetic account and answers ACCEPT or REJECT with ordered reasons. It is a library with a command line interface. It does not trade, use market data, persist anything or call an LLM (brief of change 0001).

ADR 0004 requires the product to declare its layers in `config/architecture.toml`; the declaration is empty until this first change. The forces:

- The rules carry the value of the product and must be exact at boundaries (a risk equal to the limit is allowed), so they must be easy to test exhaustively without files or clocks.
- The request time defaults to the current time; INV-008 allows reading the clock only through a Clock port.
- Inputs come from TOML files (rule configuration, account) and command line options; INV-016 makes every runtime dependency an ADR-level decision.
- Change 0002 will modify the daily loss rule (open position losses); the rules must be changeable without touching the CLI.

## Decision

We will declare these layers in `config/architecture.toml`:

- `order = ["app", "usecases", "domain"]`: `app` is the composition root (the CLI, wiring of adapters, output formatting); `usecases` holds `check_order()`, which obtains configuration, account and time through ports and calls the domain; `domain` holds the data types, decimal money helpers, the rules, the pure `check()` function and the port protocols.
- `adapters = "infra"`: TOML readers for the account and rule files and the system clock (`infra.clock`).
- `pure = ["domain"]`.
- `testing = "testing"`: fixed clock, in-memory sources and builders of synthetic accounts and orders.
- `[llm] enabled = false`.

We will use only the standard library at runtime: `decimal` for all money and sizes, `tomllib` with `parse_float=Decimal` for input files, `zoneinfo` for the trading window's time zone, `argparse` for the CLI. `pyproject.toml` keeps `dependencies = []`.

The library function is `orderguard.domain.check(account, order, at, rules)`; it takes the rule configuration as an argument and is pure.

## Consequences

- The rules are tested directly with in-memory values; the CLI tests only cover parsing, output and exit codes.
- Every limit lives in a TOML file, so a new limit value never needs a code change; a new kind of rule still does.
- The CLI cannot read files or the clock directly; it wires adapters into the use case. This is a few more lines than a script would need.
- Change 0002 edits the daily loss rule in `domain` and the account type; the layering keeps that change away from the CLI except for new input fields.
- The trading window rule depends on the system time zone database (`zoneinfo`) for every configured time zone, including the default UTC.
- Adding a server or another entry point later means a new module in `app` (or a new composition root layer, through a change), reusing `usecases`.

## Alternatives considered

- `app > domain` with `infra`, no use case layer: the CLI would orchestrate loading and time selection itself, and every future entry point would repeat it.
- A single flat package: fails INV-007 and mixes file I/O and the clock into the rules.
- Third-party libraries (click or typer for the CLI, pydantic for validation, tomli-w): runtime dependencies (INV-016) for functionality the standard library covers at this size.
- `usecases` declared pure as well: the declaration's pure rule allows only the standard library and the layer itself, so a use case that imports `domain` cannot be pure by that definition; it stays an ordinary layer that imports only `domain`.
