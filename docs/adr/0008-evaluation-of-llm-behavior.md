# 0008. Evaluation of LLM behavior

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness

## Context

This decision applies to a product that declares LLM use in `config/architecture.toml` (`[llm] enabled = true`); until then the evals steps are not registered. The evals files ship with every project, so a later change can declare LLM use without a template update.

The product's behavior depends on an LLM. Unit tests with a scripted model prove the wiring, not the quality of real responses. Prompt edits change behavior silently. LLM output is probabilistic, so a single passing run proves little.

## Decision

- Eval scenarios are TOML files in `evals/scenarios/`, validated by a JSON Schema: `id`, `area`, `prompt`, `input`, code graders in `checks` (`contains`, `not_contains`, `regex`, `json_schema`, `max_chars`), optional `judge` rubric, and `k`.
- `evals/run_evals.py` is product-agnostic: it calls a target configured as `[tool.harness.evals] target = "module:function"`, runs each scenario `k` times, and reports **pass^k** (all k runs pass, the reliability measure) and **pass@k** (at least one passes).
- **Offline mode** uses the target's scripted model and never calls a real LLM; it runs in CI and `verify_feature.py`. **Online mode** calls the real model and may use the LLM judge (`evals/judge.md`); the owner runs it deliberately.
- Results go to `evals/results/<timestamp>.jsonl`; `evals/baseline.json` holds the last accepted scores, and a regression beyond a threshold fails.
- Scenarios and fixtures are protected (INV-001) and synthetic (INV-017). A prompt text change needs a version bump and an eval run (INV-013).

## Consequences

- Prompt and model changes have a measurable before and after.
- Online evals cost money and time, so they are explicit owner actions.
- Evals reduce risk; they do not prove correctness (documented limit).

## Alternatives considered

- Only manual testing in the product's user interface: not repeatable.
- LLM judge for everything: expensive and itself nondeterministic; code graders come first.
- Third-party eval frameworks: a dependency for something small enough to own.
