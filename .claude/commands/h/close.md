---
description: Close the change (implemented), then show the PR text and the exact push and PR commands
allowed-tools: Bash(.venv/bin/python harness/flow.py *)
---

!`.venv/bin/python harness/flow.py pr`

Show the output above to the developer exactly as it is, in a code block.

If the output has a line starting with `Run: `, run exactly that command (the text after `Run: `) with the Bash tool and nothing else; Claude Code asks the developer to confirm it. Then show its output exactly as it is, in a code block. If the developer declines, stop. If there is no `Run: ` line, run nothing. If that command succeeded, run `.venv/bin/python harness/flow.py pr` with the Bash tool and show its output exactly as it is, in a code block.

Never run `git push` or `gh pr create` yourself: the developer runs them.
