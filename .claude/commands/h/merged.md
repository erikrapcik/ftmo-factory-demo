---
description: After the PR is merged - record the final status merged (commit on the change branch)
allowed-tools: Bash(.venv/bin/python harness/flow.py *)
---

!`.venv/bin/python harness/flow.py merged`

Show the output above to the developer exactly as it is, in a code block.

If the output has a line starting with `Run: `, run exactly that command (the text after `Run: `) with the Bash tool and nothing else; Claude Code asks the developer to confirm it. Then show its output exactly as it is, in a code block. If the developer declines, stop. If there is no `Run: ` line, run nothing.
