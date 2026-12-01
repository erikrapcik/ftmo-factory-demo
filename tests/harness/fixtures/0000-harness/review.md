# 0000. development harness bootstrap: review

This change is retroactive. Its gates were the owner's decisions during the bootstrap, recorded in `docs/harness-build-plan.md`.

## Gate 1 equivalent (2026-11-27)

- M0 plan reviewed; decisions D1 to D12 taken (layer names, pyright strictness, `jsonschema`, models and limits, web tools, branch flow, repository visibility, tooling, command namespace, REQ-CORE-002, owner session, lock trailer).
- ADRs 0001 to 0008 accepted.

## Gate 2 equivalent (2026-11-27)

- Every milestone reviewed by the owner before the next one started: M1 foundation, M2 governance documents, M3 core scripts, M4 Claude Code integration (verified in a real session: `claude doctor`, `/h:status`), M5 loops and prompts, M6 quality gates, M7 evals.
- Later owner decisions: change 0001 is `major`; MIT license; `-n` blocked only for `git commit`; loops refuse inside Claude Code; the repository stays private (D7 revised).

### Evidence

- `harness/check_all.py` green on `harness/bootstrap` (all steps; `change` skipped off a change branch).
- Self-tests H01 to H25 plus additional cases in `tests/harness/`; architecture rules in `tests/architecture/`.
- No eval scenarios yet; the eval runner is tested against a dummy target (H22).
