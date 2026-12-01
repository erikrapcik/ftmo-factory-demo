# Questions

Open questions from agents to the owner (INV-005). Agents add and read entries; only the owner writes answers and changes status. An open question blocks only the features whose `blocked_by` references it.

Format (append new entries at the end, IDs sequential, never reused):

```
## Q-NNN: <short question>
- Status: open | answered | closed
- Asked: YYYY-MM-DD by <role>, feature <ID or ->, change <ID or ->
- Question: what exactly is unclear, with file and requirement references.
- Options considered:
  1. ...
  2. ...
- Owner answer:
```

<!-- Entries start below this line. -->
