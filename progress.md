# Progress log

Append-only session log. Every agent session appends exactly one block at the end; existing lines are never edited (checked by the pre-commit hook). Format:

```
## YYYY-MM-DD HH:MM | <role> | <feature ID or change ID or -> | session <id>
- Did:
- Verification: passed | failed (reason) | not applicable
- Decisions and surprises:
- Next session should know:
```
