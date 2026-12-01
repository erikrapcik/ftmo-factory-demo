---
description: Open a new change from a request or a brief file; after confirmation the planner starts
argument-hint: <slug> <request in plain words, or a path to a brief file>
allowed-tools: Bash(.venv/bin/python harness/flow.py *), Bash(sed -n *)
---

The developer opens a change: $ARGUMENTS

The first word is the slug (lowercase words with hyphens); the rest is the request, or a path to a brief file.

Classes (`changes/README.md`, section 1):

!`sed -n '/^## 1. Classes/,/^## 2. /p' changes/README.md`

Current state:

!`.venv/bin/python harness/flow.py status`

1. If the state above is not on `main` without an open change, show it and stop: the developer finishes or switches first (its `Next:` line says how).
2. If the slug is not lowercase words with hyphens, propose one and wait for the developer.
3. If the rest is a path to a file, read it. Propose exactly one class from the table above with a one-line reason that names the row that applies. Ask the developer to confirm the class (or name another) and wait.
4. Then run exactly `.venv/bin/python harness/change.py new <slug> --class <class> --brief '<rest>'` with the Bash tool, `<rest>` unchanged in single quotes (each `'` inside it written as `'\''`). Claude Code asks the developer to confirm it. It creates the change and its branch, saves the brief as `changes/NNNN-<slug>/brief.md` and starts the planner in a new Terminal window (draft mode for `major` and `harness`, detail mode for `fix` and `minor`).
5. Show its output exactly as it is, in a code block, and finish with `Next: /h:status`.

Do not write the proposal, specs or tests yourself: the planner does.
