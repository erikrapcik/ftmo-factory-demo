# Evals

Evaluation of LLM behavior (ADR 0008). Active once `config/architecture.toml` declares LLM use (`[llm] enabled = true`): only then do `check_all.py` and `verify_feature.py` run the evals steps, and a feature may list eval scenarios. The files ship with every project, so a later change can turn LLM use on without a template update. Unit and acceptance tests prove the wiring with a scripted model; evals measure how the real prompts behave, repeatedly, so a prompt or model change has a measurable before and after.

## Layout

| Path | What | Who writes it |
|---|---|---|
| `scenarios/*.toml` | eval scenarios, schema `harness/schemas/eval_scenario.schema.json` | planner on a change branch, owner (protected, INV-001) |
| `fixtures/` | synthetic input data only, never real personal data (INV-017) | planner, owner (protected) |
| `judge.md` | LLM judge prompt template (`string.Template`: `$rubric`, `$input`, `$output`) | owner |
| `run_evals.py` | product-agnostic runner | owner |
| `baseline.json` | last accepted scores per mode | owner (`--update-baseline`) |
| `results/` | one JSONL file per run (gitignored) | the runner |

## Scenario format

```toml
id = "greets-by-name"
area = "CORE"
prompt = "greeter"               # prompt name from its front matter
description = "The assistant greets the user by first name."
reqs = ["REQ-CORE-010"]
k = 5                            # runs per scenario
fixtures = ["users/alice.json"]  # optional, under evals/fixtures/

[input]
message = "Hi, I'm Alice."

[[checks]]
type = "contains"                # see "Check types" below
value = "Alice"

[[checks]]
type = "max_chars"
value = 400

[[checks]]
type = "json_list_has"           # for a target that returns JSON
path = "commitments"
match = { n = "A", at = "14:00" }

[judge]                          # optional, online mode only
rubric = "Warm, one short paragraph, no medical advice."
min_score = 0.7
```

## Check types

| Type | Fields | Passes when |
|---|---|---|
| `contains`, `not_contains` | `value`, optional `ignore_case` | the output contains (does not contain) `value` |
| `regex` | `value`, optional `ignore_case` | the pattern matches somewhere in the output |
| `max_chars` | `value` | the output has at most `value` characters |
| `max_sentences` | `value` | the output has at most `value` sentences (split after `.`, `!`, `?` or an ellipsis followed by whitespace) |
| `no_dashes` | | the output contains neither U+2013 nor U+2014 |
| `json_schema` | `value` (a schema) | the output is JSON valid against the schema |
| `json_eq` | `path`, `value` | the JSON value at the dotted `path` equals `value` |
| `json_list_has` | `path`, `match` | the JSON list at `path` has an object item containing every pair of `match` |
| `json_list_len` | `path`, `min` and/or `max` | the JSON list at `path` has a length within the bounds |

`path` is dotted (`a.b.0.c`; digits index lists). Output that is not JSON, or a missing path, fails a `json_*` check with a clear detail. Comparisons follow JSON types: `true` never equals `1`, while `1` equals `1.0`. TOML has no null, so checks for null values use `json_schema`. `max_sentences` is a heuristic: Slovak ordinals and abbreviations such as `3. mája` count as sentence ends.

## Target

`[tool.harness.evals] target = "module:function"` in `pyproject.toml`, called as `target(scenario, context) -> str` with `context = {"mode", "run", "fixtures_dir"}`. In `offline` mode the target uses its scripted model and never calls a real LLM; in `online` mode it calls the real one. The optional judge is `[tool.harness.evals] judge = "module:function"`, called with the rendered `judge.md` and returning text that contains a JSON object `{"score": 0..1, "reason": "..."}`.

## Metrics

Each scenario runs `k` times. A run passes when every check passes and, online with a judge, the score reaches `min_score`.

- **pass^k** (per scenario 1 if all k runs pass): reliability, the number that matters for a feature people rely on.
- **pass@k** (per scenario 1 if at least one run passes): capability.

Aggregates are means over scenarios.

## Running

| Command | When |
|---|---|
| `.venv/bin/python evals/run_evals.py --offline` | CI, `check_all.py`, `verify_feature.py` (for a feature's listed scenarios) |
| `.venv/bin/python evals/run_evals.py --online` | the owner, deliberately: it costs money and time |
| `HARNESS_ROLE=owner .venv/bin/python evals/run_evals.py --online --update-baseline` | after accepting a prompt or model change |

A run fails when the aggregate pass^k, or any scenario's pass^k, is more than `threshold` (default 0.05, `[tool.harness.evals] threshold`) below the baseline of the same mode. Without a baseline, every scenario must pass. A prompt change needs a version bump and an eval run noted in the change's `review.md` (INV-013).

Evals reduce risk; they do not prove correctness.
