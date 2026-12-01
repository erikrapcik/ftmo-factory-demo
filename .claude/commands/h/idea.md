---
description: Add an idea entry to the backlog in feature_list.json
argument-hint: <idea in plain words>
allowed-tools: Bash(harness/bin/py harness/backlog.py *)
---

Add this idea to the backlog: $ARGUMENTS

Choose a short title (at most about 8 words) and a kind (`feature`, `fix`, `refactor`, `harness`), then run:

`harness/bin/py harness/backlog.py add-idea "<title>" --kind <kind> --description "<one or two sentences>"`

Report the new feature ID. Ideas are not buildable; they become features only through a change.
