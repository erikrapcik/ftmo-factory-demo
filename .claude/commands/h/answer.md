---
description: Record the owner's answer to a question and commit it
argument-hint: <Q-ID> <answer>
allowed-tools: Bash(.venv/bin/python harness/flow.py *)
---

The developer answers: $ARGUMENTS

Run exactly `.venv/bin/python harness/flow.py answer <Q-ID> '<answer>'` with the Bash tool, where `<Q-ID>` is the first word of the arguments above and `<answer>` is the rest, unchanged, in single quotes (write each `'` inside it as `'\''`). Claude Code asks the developer to confirm it. Show its output exactly as it is, in a code block. Do not edit `harness/questions.md` yourself and do not rephrase the answer.
