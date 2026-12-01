# Architecture decision records

Decisions that shape the product or the harness, in Michael Nygard's format (`template.md`).

- File name: `NNNN-<slug>.md`, numbers sequential and never reused.
- Status: `proposed`, `accepted`, `superseded by NNNN`, `deprecated`. Only the owner sets `accepted`.
- A planner may add new ADRs with status `proposed` inside a change; they are accepted at that change's gate 1.
- Never rewrite an accepted ADR's decision. Supersede it with a new ADR and update the old one's status line only.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | accepted |
| [0002](0002-three-harness-layers.md) | Three harness layers | accepted |
| [0003](0003-python-uv-dependency-policy.md) | Python 3.12 with uv; dependency policy | accepted |
| [0004](0004-layered-architecture.md) | Layered architecture enforced by import contracts | accepted |
| [0005](0005-spec-driven-change-workflow.md) | Spec-driven change workflow with gates | accepted |
| [0006](0006-enforcement-over-instruction.md) | Enforcement over instruction | accepted |
| [0007](0007-roles-via-harness-role.md) | Roles via HARNESS_ROLE and their limits | accepted |
| [0008](0008-evaluation-of-llm-behavior.md) | Evaluation of LLM behavior | accepted |
| [0009](0009-orderguard-architecture.md) | orderguard architecture: pure rule domain, use cases, CLI composition root, infra adapters | accepted |
