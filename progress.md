# Progress log

Append-only session log. Every agent session appends exactly one block at the end; existing lines are never edited (checked by the pre-commit hook). Format:

```
## YYYY-MM-DD HH:MM | <role> | <feature ID or change ID or -> | session <id>
- Did:
- Verification: passed | failed (reason) | not applicable
- Decisions and surprises:
- Next session should know:
```

## 2026-12-01 12:43 | planner | 0001-orderguard-v1 | session 0c9bc4ed-1a60-4ebf-8dfd-a5fd24de2322
- Did: draft mode. Wrote `changes/0001-orderguard-v1/proposal.md` and `design.md` from the owner's brief, and proposed ADR 0009 (architecture: `app > usecases > domain`, adapters `infra`, pure `domain`, no LLM, no runtime dependencies).
- Verification: `change.py validate` reports only the expected draft-mode spec impact mismatches (16 provisional requirements in areas RULES and CLI, no specs written yet).
- Decisions and surprises: `pyproject.toml` and a root `fixtures/` folder are owner-only, so the console script, the version and the location of the account fixtures are open questions (Q2, Q6). The library function needs the rule configuration as an argument, which the brief does not mention (Q7).
- Next session should know: Q1, Q2, Q6 and Q7 block gate 1; Q3 to Q5 and Q8 to Q12 carry proposed answers that the detail session needs confirmed. The owner adds the ADR 0009 index row when accepting it.
