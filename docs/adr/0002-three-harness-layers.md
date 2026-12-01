# 0002. Three harness layers

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

"Harness" can mean the agent runtime, the tooling around development, or the code that wraps LLM calls inside the product. Mixing them makes it unclear what we build, what we configure, and what ships.

## Decision

We will keep three layers separate in code and documentation:

1. **Inner harness**: Claude Code itself (tool loop, context, permissions, hooks API). We configure it through `.claude/` and CLI flags; we do not build it.
2. **Development harness**: everything in this repository that makes unattended, multi-session development reliable: sources of truth (`specs/`, `changes/`, `feature_list.json`, `INVARIANTS.md`, `docs/adr/`), roles and permissions, enforcement (hooks, integrity lock, verify script, CI), session loops and prompts, progress memory, and evaluation tooling. It lives in `harness/`, `.claude/`, `evals/` and `tests/harness/`, and never imports product code except through configured entry points.
3. **Operational harness**: product code that wraps every LLM call at runtime (versioned prompts, ModelRunner port, structured output validation, budgets, guards, run log). It exists only in a product that declares LLM use in `config/architecture.toml`, lives in the layer that declaration assigns it to, and is specified by product changes. The development harness only provides the checks that enforce its conventions (INV-009, INV-010, INV-013), active once LLM use is declared.

## Consequences

- The development harness can be reused for another product: product names and paths come from `[tool.harness]` in `pyproject.toml`.
- The operational harness is tested like any product code.
- Readers can tell which rules are about building the product and which are about running it.

## Alternatives considered

- One "harness" concept: simpler to name, but blurs ownership and reuse.
- Putting operational concerns into the development harness (for example a generic LLM wrapper in `harness/`): couples development tooling to product runtime.
