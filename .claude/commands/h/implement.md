---
description: Implement the next feature exactly as a coding agent would (same rules, same verification)
---

Implement exactly one feature, following `harness/prompts/coding.md` step by step, with the same rules as an unattended coding session:

- Get the feature with `.venv/bin/python harness/verify_feature.py --next` and read its context pack with `.venv/bin/python harness/context.py <ID>`.
- Write the feature's own tests first in `tests/features/test_<ID>_<topic>.py`, then the minimal implementation.
- Never edit acceptance tests, specs, eval scenarios or frozen tests; if one seems wrong, add a question to `harness/questions.md` and stop working on this feature.
- Commit as `<ID>: <title>` with `--trailer "Harness-Role: <your role>" --trailer "Harness-Feature: <ID>"`, then run `.venv/bin/python harness/verify_feature.py <ID>`.
- Append a block to `progress.md` and commit it as `<ID>: progress` with the same trailers.
