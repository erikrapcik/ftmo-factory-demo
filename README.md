# orderguard

Pre-trade order validation against configurable risk rules (synthetic demo)

This repository is built through a spec-driven agent development harness. The harness comes from a Copier template; `.copier-answers.yml` records the template source and version.

- Entry point for agent sessions: `CLAUDE.md`
- Operating manual: `docs/harness.md`
- What the system does: `specs/`
- What is changing: `changes/`

## Setup

```
./init.sh
.venv/bin/python harness/doctor.py
.venv/bin/python harness/check_all.py
```

## Harness updates

```
copier update --defaults
./init.sh
HARNESS_ROLE=owner .venv/bin/python harness/adopt.py
```

See `docs/harness.md`, section 13.
