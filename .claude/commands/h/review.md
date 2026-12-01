---
description: Run the read-only reviewer subagent on the current branch's diff against main
allowed-tools: Bash(git diff *), Bash(git log *)
---

Branch summary:

!`git log --oneline main..HEAD 2>/dev/null | head -50`

Changed files:

!`git diff --stat main...HEAD 2>/dev/null | tail -60`

Use the `reviewer` subagent to review the diff of this branch against `main` (`git diff main...HEAD`). Give it the list of changed files above and ask it to read them. Then present its findings table to the owner unchanged, followed by your own one-paragraph assessment. If this branch is a change branch, offer to append the findings to `changes/<NNNN-slug>/review.md` under a new "Gate N review" section; write it only if the owner agrees.
