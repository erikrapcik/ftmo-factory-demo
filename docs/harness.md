# Harness operating manual

How the development harness works, for the owner and for agents. Version: see `harness/VERSION`. The harness comes from a Copier template (`.copier-answers.yml` names the source and version; section 13 explains setup and updates). The history of the harness is in `docs/harness-changelog.md`.

## 1. Three layers

| Layer | What | Where | We... |
|---|---|---|---|
| Inner harness | Claude Code: tool loop, context management, permissions, hooks API | installed CLI | configure it (`.claude/`, CLI flags) |
| Development harness | sources of truth, roles, enforcement, session loops and prompts, progress memory, eval tooling | `harness/`, `.claude/`, `specs/`, `changes/`, `evals/`, `tests/harness/` | build it (this repository) |
| Operational harness (only for a product that declares LLM use in `config/architecture.toml`) | runtime wrapper around every LLM call: versioned prompts, ModelRunner port, output validation, budgets, guards, run log | the layer of `src/orderguard/` the architecture declaration assigns it to | specify it as product, through changes |

See ADR 0002.

## 2. Principles

- **The spec is the source of truth.** Behavior not in `specs/` is not built. Specs change only through `changes/`.
- **Enforcement over instruction.** Every rule that matters is enforced by a tool; rules that are only written are marked `review only` in `INVARIANTS.md` and are ratchet candidates.
- **A feature is done only when a script says so** (`verify_feature.py`).
- **Tests that define behavior are owned by the owner.** Coding agents cannot change acceptance tests or their own frozen tests.
- **One feature per coding session, one commit per feature, the branch always green.**
- **Never guess.** Ambiguity becomes a question; the agent moves to other unblocked work.
- **Change is the normal case.** The first product build is just the first large change.
- **Ratchet.** When the same failure happens twice, add a check; record it in `docs/harness-changelog.md`. Remove checks that no longer earn their cost.
- **Honest limits** are written down (section 11).

## 3. Sources of truth

| Artifact | Purpose | Format |
|---|---|---|
| `specs/*.md` | what the system does now | `specs/_conventions.md` |
| `changes/NNNN-<slug>/` | what is going to change and why | `changes/README.md` |
| `feature_list.json` | execution backlog | `harness/schemas/feature_list.schema.json` |
| `config/architecture.toml` | the product's shape: layers, adapter package, pure layers, test-facing package, LLM use (section 10) | TOML, `harness/architecture.py` |
| `INVARIANTS.md` | what must never happen, and what enforces it | table |
| `docs/adr/` | why things are the way they are | Nygard ADRs |
| `docs/inputs/` | raw input material for changes (the owner's requirements, legacy specifications); read-only reference for agents, owner only; skipped by ruff, pyright, pytest and the long dash test, always covered by the secret and personal data scan | as provided |
| `progress.md` | append-only session log | block per session |
| `harness/questions.md` | questions from agents to the owner | `Q-NNN` entries |
| `harness/logs/*.jsonl` | sessions, hook decisions, verify results (gitignored) | JSON lines |

### Feature lifecycle

`idea` (anyone may add, `change: null`, not buildable) becomes `todo` only through a change. `todo` becomes `done` only through `verify_feature.py`, which also writes the volatile fields `passes`, `verified_at`, `verified_commit`. `blocked` names a question in `blocked_by`. `dropped` is final.

## 4. Roles and permissions

The role is `HARNESS_ROLE` (ADR 0007): `owner`, `planner`, `initializer`, `coding`, `reviewer`. Unset means an undeclared interactive session: protected writes are blocked like for `reviewer`.

The matrix below is generated from `harness/common.py` by `harness/gen_docs.py`; a test keeps them equal. W = may write, R = read only, S = only through harness scripts.

<!-- BEGIN GENERATED: permission-matrix -->
| Path | owner | planner | initializer | coding | reviewer |
|---|---|---|---|---|---|
| `progress.md`, `harness/questions.md` | W | W | W | W | W |
| `tests/features/**` (frozen) | W | R | R | R | R |
| `tests/features/**` (not frozen) | W | R | W | W | R |
| `src/**` | W | R | W | W | R |
| `tests/acceptance/**` | W | W on change branch | R | R | R |
| `evals/scenarios/**`, `evals/fixtures/**` | W | W on change branch | R | R | R |
| `specs/**` | W | W on change branch | R | R | R |
| `config/**` | W | W on change branch | R | R | R |
| `deploy/**` | W | R | W | W | R |
| `changes/**` | W | W | R | R | W only `review.md` |
| `feature_list.json` | W | W (never volatile fields) | S | S | R |
| `docs/adr/**` | W | W (new files, status proposed) | R | R | R |
| `docs/build-log.md` | W | R | R | R | R |
| `harness/logs/**`, `harness/state/**` | W | S | S | S | S |
| `INVARIANTS.md`, `CLAUDE.md`, `README.md`, `pyproject.toml`, `uv.lock`, `init.sh`, `harness/**`, `.claude/**` (including `settings.local.json`), `.github/**` | W | R | R | R | R |
| everything else (docs, `evals/` code, `tests/architecture/`, `tests/harness/`, `tests/conftest.py`, ...) | W | R | R | R | R |
<!-- END GENERATED: permission-matrix -->

The planner adds proposed ADRs as new files but never edits the index `docs/adr/README.md`: it lists the index rows in the proposal, and the owner adds them when accepting the ADRs.

Owner-only operations besides file writes: `integrity.py lock`, `change.py new`, `approve`, `close`, `reject`, `withdraw` and `mark-merged`, `plan.py`, `run_agent_loop.py`, `launch.py`, `flow.py answer`, `gen_docs.py --write`, starting `claude`, `--dangerously-skip-permissions`, commits with a `Harness-Lock` trailer, installing packages.

## 5. The change workflow

Summary; the full rules are in `changes/README.md`.

```
request --> change.py new --> proposal (planner draft mode)
        --> gate 1 (major, harness) --> specs + features + acceptance tests + evals (planner detail mode)
        --> reviewer subagent + change.py validate --> gate 2 (acceptance tests frozen)
        --> coding loop, one feature per session, verify_feature.py --> change.py close
        --> PR --> owner merges to main
```

Gates are recorded in the protected file `harness/approvals.json` (owner only, in the lock); `proposal.md` carries a derived copy that `change.py validate` checks against the record.

Branches: `main` only receives merged changes; work happens on `change/NNNN-<slug>`.

**The owner's decision starts the next step (2.1.0).** The developer works only in Claude Code (`docs/developer-guide.md`); `/h:status` ends with `Next: <command>`, derived by `harness/flow.py` from the branch, the gate record, `proposal.md`, the features, the questions and the session log. `change.py new --brief`, `approve --gate 1` and `approve --gate 2` record and commit the decision, then call `harness/launch.py`, which opens a new Terminal window (macOS, `osascript` with Terminal `do script`) in the project folder: `plan.py` after `new` and gate 1, `run_agent_loop.py` plus `status.py --watch` after gate 2. Each window runs one line, `cd <project> && env -u CLAUDECODE -u CLAUDE_CODE_CHILD_SESSION ... HARNESS_ROLE=<role> [caffeinate -i] .venv/bin/python harness/<script>`: the owner role for the planner and the loop (which set the agent roles themselves), `reviewer` for the read-only status window, `caffeinate -i` for agent steps. `--no-start`, `[tool.harness] auto_start = false` or `HARNESS_AUTO_START=0` only print that line; so does any platform other than macOS, a missing `osascript`, or a failing one. A failed start never undoes the decision.

## 6. Verification

`harness/verify_feature.py <ID>` is the only path to a passing feature. It checks preconditions (status, dependencies, open questions, branch, presence of `tests/features/test_<ID>_*.py`), then runs in order and stops at the first failure: the integrity check, the diff size cap (added plus deleted lines of the feature's own `<ID>:` commits, at most `max_diff_lines` in `[tool.harness.verify]`; a larger feature is split through the change), the secret scan, the security scan (bandit on the product source, blocking at `security_severity`; a justified exception carries `# nosec <test id>` with a reason), ruff check, ruff format check, pyright, the layer contracts (`checks/layers.py`), architecture tests, the feature's tests, its acceptance tests, its eval scenarios offline (with declared LLM use; a feature that lists evals without it fails), and the full regression set. It requires a clean working tree, so the agent commits the implementation first (`<ID>: <title>`). On success it writes the volatile fields with `verified_commit` set to that implementation commit, freezes the feature's tests in the integrity lock, and commits both files itself as `<ID>: verified` with `Harness-Role` and `Harness-Feature` trailers. A feature therefore produces two commits: the agent's implementation and the script's verification record. Re-verifying a done feature re-runs every step and changes nothing. `--next` picks the todo feature with the lowest `priority` number whose dependencies are done and that no open question references.

## 7. Integrity lock

`harness/protected.lock` holds sha256 hashes of every file a coding agent may not write, plus frozen feature tests. `feature_list.json` is hashed in canonical form without the volatile fields (`passes`, `verified_at`, `verified_commit`, `status`, `blocked_by`) and without `idea` entries, so harness scripts and `backlog.py add-idea` never break the lock. A forged `done` is not caught by the lock; it is caught because CI and every later `verify` run the regression set over all done features. `integrity.py check` runs in the Stop hook, the pre-commit hook and CI. Only the owner runs `lock`. `freeze` may be called without the owner role but only adds hashes for tests of a feature that is `done` with a `verified_commit`; it never removes or rewrites entries, so calling it can only make an agent's own tests harder to change. Lock changes outside the frozen section require a `Harness-Lock: owner` commit trailer, which only the owner may write.

The check knows the change lifecycle (`integrity.py check --lifecycle`, used by the pre-commit hook and `check_all.py`, so by CI): on a `change/*` branch whose change has a folder in `changes/` and a record in `harness/approvals.json` that shows it opened by the owner (`change.py new`) without gate 2, implemented or a final state, differences in paths the planner may write on a change branch (`changes/**`, `specs/**`, `config/**`, `tests/acceptance/**`, `evals/scenarios/**`, `evals/fixtures/**`, `feature_list.json`, new ADRs) are reported as pending gate 2 and do not fail. Every other difference fails, and from gate 2 on everything must match the lock. `main`, an unknown branch, a missing record file and a change that passed gate 2 are always strict. The branch is resolved by `common.resolve_branch`: the local branch when HEAD is attached (environment ignored); with a detached HEAD and only inside GitHub Actions (`GITHUB_ACTIONS=true`), `GITHUB_HEAD_REF`, otherwise `GITHUB_REF` when it is `refs/heads/...`; otherwise unknown. `guard_bash` blocks agents from setting `GITHUB_*` variables. `verify_feature.py` keeps the strict check; `stop_check` uses the lifecycle rule for the owner and undeclared sessions and the role filter for agent roles.

## 8. Claude Code integration

`.claude/settings.json` registers the hooks and the permission rules. Every hook command is `"$CLAUDE_PROJECT_DIR"/harness/bin/hook <name>`: a POSIX `sh` launcher that runs `.claude/hooks/<name>.py` with `.venv/bin/python` and fails closed when the interpreter or the script is missing. PreToolUse hooks also set `"onFailure": "block"`, so a crash or timeout blocks the tool call. Inside each hook, `_hooklib.run()` turns any unexpected error into a block (exit 2) for every role except an explicit owner, who gets a loud warning instead. Every block, error and give-up is logged to `harness/logs/hooks.jsonl` (role, hook, rule, target); `report.py` aggregates it.

| Hook | Event and matcher | What it does |
|---|---|---|
| `session_start` | SessionStart | prints role, branch, session id, the current local time, change and status, next feature, open questions, integrity status, the three latest progress entries; records HEAD for `stop_check` |
| `guard_edit` | PreToolUse `Edit\|Write\|NotebookEdit` | applies the permission matrix to the resolved target (symlinks followed, relative paths resolved against the tool's cwd); blocks writes outside the repository except temp dirs; checks that a planner never changes volatile feature fields and only adds ADRs with status proposed |
| `guard_bash` | PreToolUse `Bash` | looks behind `uv run`, `sh -c` and `bash -c`; blocks push, `git branch` ref changes, `git diff`/`log --output`, `find -exec`/`-delete`/`-fprint`, `uv run --with`, history rewrites, `--no-verify`, `core.hooksPath` changes, `Harness-Lock` trailers, `curl`/`wget`/`sudo`, starting `claude`, `--dangerously-skip-permissions`, setting `HARNESS_ROLE`, owner-only harness commands, package installs, `rm` outside the repository, and shell writes onto paths the role may not write |
| `guard_web` | PreToolUse `WebFetch\|WebSearch` | owner only (D5) |
| `guard_agent` | PreToolUse `Agent\|Task` | agent roles run subagents in the foreground only (1.4.0) |
| `stop_check` | Stop | integrity lock (agent roles: minus files the role may write; owner and undeclared sessions: the lifecycle-aware rule, so planner edits pending gate 2 are not reported), harmful local settings; for coding and initializer also a clean tree, a green regression, a `progress.md` block with this session's id, and commits since session start that start with a feature ID and carry `Harness-Role`; gives up after 3 consecutive blocks and logs it; never blocks the owner |

Permission rules ask for confirmation, in every permission mode including auto and for the owner, before `change.py new`, `approve`, `close`, `reject`, `withdraw`, `mark-merged`, `integrity.py lock`, `adopt.py`, `launch.py`, `flow.py answer`, and direct edits of `harness/approvals.json` and `harness/protected.lock` (rules such as `Bash(*change.py approve*)` in `permissions.ask`; ask rules match past leading variable assignments and inside compound commands, and are denied in the loops' `dontAsk` mode). Claude may run them only with the owner's confirmation. Permission rules allow routine commands (tests, lint, read-only harness scripts, everyday git) and deny reading secret files, `git push`, `git reset --hard`, `git rebase`, `--no-verify`, `curl`, `wget`, `sudo` and `claude`. `WebFetch` is allowed without a prompt for documentation domains; `guard_web` limits web tools to the owner.

Claude Code applies changes to `.claude/settings.json` to a running session immediately (observed during M4), so a hook change takes effect in the session that writes it.

Subagent `.claude/agents/reviewer.md` (tools `Read, Grep, Glob`) returns findings ranked by severity. Slash commands live in `.claude/commands/h/`, one per step of `docs/developer-guide.md`: `/h:status`, `/h:new`, `/h:plan`, `/h:proposal`, `/h:spec`, `/h:approve`, `/h:questions`, `/h:answer`, `/h:build`, `/h:close`, `/h:merged`, `/h:help`, and `/h:review`, `/h:implement`, `/h:adr`, `/h:ask`, `/h:idea`. The step commands insert the output of `harness/flow.py` (`!` expansion, read only) and the model passes it on unchanged; a decision or a start appears as a `Run:` line that the model runs as it is, through a `permissions.ask` rule, so the owner confirms each one. No command runs an owner decision during expansion (`tests/harness/test_launch_flow.py`). Gate checklists are in `changes/_templates/gate-checklists.md`.

## 9. Agent loops and prompts

Both loop scripts are started by the owner from a plain terminal only. They refuse to start inside a Claude Code session, detected by `CLAUDECODE=1` (documented: set in every subprocess Claude Code spawns, Bash tool, hooks, status line and MCP servers; IDE terminals with the Claude extension set it too) or `CLAUDE_CODE_CHILD_SESSION=1` (set for tool and hook subprocesses). `guard_bash` additionally blocks agents from starting either script and from unsetting these markers.

`harness/run_agent_loop.py` builds the current change, one feature per session:

- refuses on `main`, off a change branch, for a change without gate 2 in `harness/approvals.json` (or with a final state), with a dirty tree (unless the last session of the change was interrupted by a usage limit, see below), inside Claude Code, or while another loop holds `harness/state/loop.lock` (a stale lock of a dead process is taken over);
- role: `initializer` while the first feature without dependencies of `[tool.harness.loop] initializer_change` is not done, `coding` afterwards; the feature is chosen by the `change` field and the `--next` order, never by a literal ID;
- each session is `claude -p` with the role prompt from `harness/prompts/`, the feature named in the prompt, `HARNESS_ROLE` set, `--output-format stream-json --verbose`, `--max-turns`, the role's model from `[tool.harness.models]`, `--setting-sources project`, `--permission-mode dontAsk --permission-prompts none`, an explicit `--allowedTools` list built from `agent_session.SHELL_COMMANDS[role]` (in `dontAsk` mode every other command is refused, and a compound command only runs when every part is allowed) and `--disallowedTools WebFetch WebSearch`; each role prompt lists the same command forms in its "Shell commands" section and explains what a refusal means, and `tests/harness/test_shell_access.py` keeps prompts and allowlist in sync; the session markers are removed from the child environment;
- one record per session in `harness/logs/sessions.jsonl` (role, feature, attempt, session id, exit code, turns, cost if reported, verify result, clean tree, hook blocks, stop reason; `error_text` for a failed session); the full event stream of each session in `harness/logs/sessions/<session_id>.jsonl`;
- a feature that fails `max_attempts` sessions gets a question in `harness/questions.md` and is marked `blocked` (committed by the loop);
- stops on `max_sessions`, the optional `MAX_COST_USD`, `stall_limit` sessions in a row without a newly passing feature, nothing buildable left (`change_complete`, `blocked_by_questions`, `no_buildable_features`), a dirty tree after a session, a usage limit beyond the wait budget (`usage_limit`), or Ctrl-C; prints a summary with the next action. Exit 0 only when the change is complete.

Limits come from `[tool.harness.loop]`, overridden by `MAX_SESSIONS`, `MAX_TURNS`, `STALL_LIMIT`, `MAX_ATTEMPTS`, `MAX_COST_USD` and by flags. Models can be overridden per role with `HARNESS_MODEL_<ROLE>`. `claude` is found through `HARNESS_CLAUDE_BIN`, `PATH`, then `~/.local/bin/claude`. When nothing is left to build, the loop reports that (`change_complete`, `blocked_by_questions`, `no_buildable_features`) before it applies the session limit. Coding and initializer sessions may also run the product command line (`uv run <package> *`, the package from `[tool.harness]`).

**Usage limits** (change 0008, `harness/waiting.py`). A failed session (an error result, a non-zero exit, or a stream without a result event) whose result, errors, stderr or a message the CLI synthesized itself (never text the agent wrote) says "hit your ... limit" or "usage limit reached" (never "not your usage limit", the throttling message) is a usage limit: logged with `event: usage_limit`, `verify: interrupted`, the message, the reset time and the wait; it never counts toward `max_attempts`, `stall_limit` or `max_sessions` and never blocks a feature. The loop waits until the reset time in the message (a clock time read in the machine's local time zone, the next occurrence, plus 2 minutes; or a legacy unix time; a reset less than a minute away counts as none), or without one backs off 15, 30, then 60 minutes, as long as the total of all waits in this run of the loop stays within `HARNESS_MAX_WAIT` (`[tool.harness.loop] max_wait`, default `8h`; the budget is per run and is not reset by working sessions, so one night covers about two five-hour windows); a reset beyond the budget stops the loop at once with the reset time in the summary. The next session runs on the same feature with a note to run `git status` and `git diff` and continue the unfinished work; a dirty tree is accepted only in that case: the interruption is the change's last session record, HEAD and the set of uncommitted paths are exactly as recorded, and the feature is still buildable (todo, dependencies done, not blocked); otherwise the loop refuses to start as before. A session that passed verify before the limit hit is an ordinary passed session. `plan.py` does the same for planner sessions (`--change NNNN` accepts a dirty tree only after a logged planner interruption).

**Progress** (change 0008). Each session shows a live line `[s<n> <feature> <area> | <step> | <elapsed> | <last action>]` (updated in place on a terminal, one line per agent action otherwise), a summary after the session (verify result, done X of N, remaining, blocked, open questions), and one warning per silence period when no agent event arrives for `HARNESS_SILENCE_WARN` (`silence_warn`, default `5m`). `harness/status.py [--watch] [--json]` shows the change's progress, recent sessions and the live state from `harness/state/loop-live.json` in a second terminal. When the loop or the planner stops, and when a usage-limit wait longer than an hour starts, macOS shows a notification through `osascript` (`HARNESS_NOTIFY=0` or `notify = false` turns it off; it never fails the loop). Run long loops under `caffeinate -i` so the Mac does not sleep, for example `caffeinate -i .venv/bin/python harness/run_agent_loop.py`.

`change.py close` retires the backlog ideas a change implemented (listed in its `ideas` front matter: status `retired`, the change recorded, the ID never reused) and prints a PR description that fits the change (features, ideas, session statistics).

`harness/plan.py "<request>" --class <c>` creates a change and runs a planner session; `--change NNNN` plans an existing change (it switches to the change branch). Mode `draft` for a `major` or `harness` change before gate 1, `detail` otherwise.

Prompts (`harness/prompts/`): `coding.md` (one feature: context pack, regression baseline, tests first, minimal implementation, commit with trailers, verify, progress, stop), `initializer.md` (coding rules plus environment setup and the skeleton feature), `planner.md` (draft and detail modes, never invent requirements).

Since 1.4.0 the loop runs the regression set before every session. Red together with an open question stops it at once (`red_regression_with_open_question`), because no agent can repair the base while the owner's answer is pending; red without questions becomes the session's first task. A session whose verification failed at the diff size cap is not retried: the loop writes a "split the feature" question and blocks the feature (the cap is never raised automatically). `plan.py` logs a session that failed, hit the turn limit or left a detail change not ready for gate 2 as `unfinished`, prints no gate hint for it, and continues it with `--change NNNN --continue` (also on the dirty tree it left, if nothing else changed). Agent roles run subagents in the foreground only (`guard_agent`), so an unattended session never ends while its reviewer still works. `harness/audit.py <NNNN>` writes the audit report of a change.

## 10. Quality gates and CI

`harness/check_all.py` runs every step and reports all failures at once: `ruff`, `format`, `pyright`, `imports` (layer contracts derived from `config/architecture.toml` by `checks/layers.py`), `pytest` (harness, architecture, features, acceptance), `integrity`, `trace` (`--strict`), `change` (`change.py validate` on a change branch), `secrets` (`checks/secret_scan.py`), `security` (`checks/security_scan.py`), `lock` (`checks/lock_trailers.py`), `docs` (`gen_docs.py --check`), and with declared LLM use `prompts` (`checks/prompt_versions.py`) and `evals` (offline runner). Without declared LLM use the last two steps do not exist: they are neither run nor listed. `--steps` runs a subset. CI (`.github/workflows/ci.yml`) runs exactly this on every push and on pull requests to `main`, plus `checks/pr_gate.py`: a PR to `main` must come from a change branch whose change is `implemented` (or from `harness/bootstrap` with the retroactive change `0000-harness`), and `change.py validate` must pass for that change. Actions are pinned by commit SHA. The repository is private on a free GitHub plan, which offers no branch protection or rulesets, so `main` is protected only by the local git hooks, the permission deny rules and `guard_bash` (agents never push), CI results, and the owner's discipline to merge only through PRs with green CI.

| Check | Enforces |
|---|---|
| `checks/layers.py`: import-linter contracts derived from `config/architecture.toml` (layers, only the composition root imports the adapter package, the adapter package imports only pure layers, nothing imports the test-facing package), plus any contracts the project adds under `[tool.importlinter]` | INV-007 |
| `tests/architecture/`: the declaration is valid; every package in `src/orderguard/` is declared; clock and randomness only in the configured adapter modules; processes and network only in the adapter package; LLM SDKs only in the adapter package and only with declared LLM use; pure layers stdlib only; non-code files only JSON Schemas in `schemas_dir` and, with declared LLM use, prompts in `prompts_dir` with versioned front matter; acceptance tests import only the area's test-facing interface; no string literals with `copy_letters` outside `copy_modules` (copy catalogue); no module over `max_module_lines` unless listed in `module_size_exceptions` with an ADR | INV-007, INV-008, INV-009, INV-012, INV-013, package contents, copy catalogue, module size |
| `checks/prompt_versions.py` (with declared LLM use): a changed prompt body needs a higher semver; versions never go down; a changed prompt without an eval note in `review.md` warns | INV-013 |
| `change.py validate`: the declaration is valid, every package on the change branch is declared, eval scenarios only with declared LLM use; a warning while no layers are declared | INV-007 |
| `checks/secret_scan.py`: secret formats; `personal_data_denylist.txt` (path globs, generic patterns such as e-mail addresses and IBANs); private literal denylist outside the repository, reported by entry number only; `secret_allowlist.txt` for false positives | INV-006, INV-017 |
| `checks/lock_trailers.py`: commits that change the lock's `files` section or remove or rewrite frozen entries carry `Harness-Lock: owner`; agent roles may not write that trailer | D12 |

Evals (`evals/`, ADR 0008, details in `evals/README.md`), active once `config/architecture.toml` declares LLM use (the files ship with every project, so a later change can turn LLM use on without a template update): TOML scenarios validated by `harness/schemas/eval_scenario.schema.json`, a product-agnostic runner `evals/run_evals.py` calling `[tool.harness.evals] target`, code graders (`contains`, `not_contains`, `regex`, `json_schema`, `max_chars`, `max_sentences`, `no_dashes`, and `json_eq`, `json_list_has`, `json_list_len` for structured output), an optional LLM judge in online mode (`evals/judge.md`, untrusted text inside DATA markers), pass^k and pass@k per scenario, results in `evals/results/`, and a regression check against `evals/baseline.json` per mode. CI, `check_all.py` and `verify_feature.py` run offline mode only; online runs and `--update-baseline` are deliberate owner actions.

Git hooks (`harness/git-hooks/`, installed by `init.sh` through `core.hooksPath`) protect every local commit, including the owner's: `pre-commit` runs the integrity check, ruff on staged Python files, the append-only check of `progress.md`, and the secret scan of staged content including the private denylist; `commit-msg` runs the lock trailer check for the commit being made.

### Architecture declaration

The product's shape is a decision of the project, not of the template. `config/architecture.toml` declares it (`harness/architecture.py` reads it; every check above derives from it):

```toml
[layers]
order = ["app", "usecases", "domain"]  # top to bottom; order[0] is the composition root
adapters = "infra"                     # imported only by order[0]; imports only `pure` layers
pure = ["domain"]                      # standard library only
testing = "testing"                    # test-facing package; nothing else in src imports it

[llm]
enabled = false                        # true activates INV-009, INV-010 and INV-013
```

- The template creates the file empty and a product package with only `testing`. An empty declaration with an empty package passes every check; the first package added fails the architecture tests and `change.py validate` until it is declared. The first change of a product therefore declares the architecture: the planner proposes it in draft mode (an ADR and the full file content in `design.md`), writes the file in detail mode, and the owner approves it at gate 2. Afterwards `config/**` is frozen for coding agents like every behavior configuration; a later change that adds a layer or LLM use changes it the same way.
- The file is project state: `copier update` never changes it.
- Declared layers that do not exist yet are left out of the contracts until a feature creates them; `doctor.py` lists them.
- LLM use (`[llm] enabled = true`) is the only switch for the LLM parts: the ModelRunner and SDK rule, the prompt front matter rule, `checks/prompt_versions.py`, the evals steps of `check_all.py` and `verify_feature.py`, and INV-009, INV-010 and INV-013. Their parameters stay in `pyproject.toml`: `[tool.harness.architecture]` `prompts_dir` and `llm_packages`, `[tool.harness.evals]`. Without it an import of an LLM SDK anywhere in the product fails: the declaration has to come first.
- `harness/checks/layers.py --print` shows the derived contracts. A product with a time-driven layer (a scheduler) and an LLM layer declares, for example, `order = ["app", "scheduler", "agent", "usecases", "domain"]`, `adapters = "infra"`, `pure = ["domain"]` and `[llm] enabled = true`; that declaration gives exactly the four contracts the template shipped up to 1.4.0.

## 11. Operational harness conventions (active once `config/architecture.toml` declares LLM use)

- Prompts are files in `prompts_dir` (`[tool.harness.architecture]`, default `src/orderguard/agent/prompts`) with front matter `name`, `version` (semver), `inputs`, `output_schema`; templates use `string.Template`; the renderer wraps every untrusted variable in DATA markers (INV-010).
- `harness/checks/prompt_versions.py`: a prompt body change without a version increase fails; a prompt change without an eval run noted in the change's `review.md` warns (INV-013).
- Every model call is logged with prompt name and version, model, latency, token or cost info if available, validation result, and fallback used (INV-009).
- Every area that calls the model has a `## Model budget` section in its spec: calls and cost per day and the fallback.

## 12. Honest limits

- `HARNESS_ROLE` is an environment variable; an agent with shell access could in principle bypass hooks. Mitigations: permission deny rules, `guard_bash`, the integrity lock checked by the Stop hook and CI, owner-only re-lock with a commit trailer check, and the owner's review of every merge.
- Shell write detection in `guard_bash` is heuristic. Claude Code's own documentation states that Bash permission rules are not a security boundary. Known gaps: code run from a script file (`python tmp.py`), writes whose target is computed at run time (variables, globs, `eval`), `git commit -F <file>` with a `Harness-Lock` trailer in the file, and tools the parser does not know. The integrity lock catches changes to protected files; CI and merge review catch the rest.
- Blocking nested `claude` sessions, `--dangerously-skip-permissions` and edits of `.claude/settings.local.json` is best effort for the same reason; the `disableAllHooks` check in `doctor.py` and `stop_check` only detects it after the fact.
- The refusal of `run_agent_loop.py` and `plan.py` inside Claude Code relies on environment variables (`CLAUDECODE`, `CLAUDE_CODE_CHILD_SESSION`). A process that clears them looks like a plain terminal; `guard_bash` blocks the obvious ways (`env -u`, `unset`, reassignment) and blocks agents from starting the scripts at all, but this is heuristic like the rest of `guard_bash`. An IDE terminal with the Claude extension also sets `CLAUDECODE`, so the loops refuse there too; use a plain terminal.
- `launch.py` (2.1.0) is started from the owner's Claude Code session, through a confirmed `/h:` command. It is owner only, blocked by `guard_bash` for agent roles and behind a `permissions.ask` rule, but those are the same heuristic layers as for `change.py approve`. The window it opens does not inherit the session's environment: Terminal starts the shell itself. This was verified on macOS 26 by opening a window from a Claude Code Bash call that had `CLAUDECODE=1` and `CLAUDE_CODE_CHILD_SESSION=1` set: without the `env -u` prefix the window's environment had no `CLAUDE*` variable and no `HARNESS_ROLE`; with the line `launch.py` builds it had only `HARNESS_ROLE=owner`. The `env -u` prefix stays so the printed line is also safe in an IDE terminal. The first `osascript` call asks for macOS Automation permission (System Settings, Privacy & Security, Automation); if it is denied, `launch.py` prints the line instead.
- `flow.py` derives `Next:` from recorded state only. A proposal counts as written when its `Why` section differs from the template; a planner that is still running is seen only through `harness/state/loop-live.json` and a live process ID.
- The private denylist works only on the owner's machine (pre-commit and local `check_all.py`); CI sees only the committed generic patterns. Pattern-based personal data detection finds e-mail addresses and IBANs, not names or free text.
- Architecture tests are static (AST): dynamic imports (`importlib`, `__import__`) and calls through aliases they cannot resolve are not detected.
- The architecture declaration knows one adapter package and one composition root. A product with several entry points or adapter packages expresses the extra rules as its own `[[tool.importlinter.contracts]]` in `pyproject.toml`; `checks/layers.py` runs them with the derived ones.
- The hint that a product updated from 1.4 uses an LLM (`adopt.py`, `doctor.py`) looks only for prompt files in `prompts_dir` and a set `[tool.harness.evals] target`; an LLM product without either gets no hint, but its first LLM SDK import fails the architecture tests.
- The copy catalogue check (`copy_letters` in `[tool.harness.architecture]`, off when empty) looks for the configured letters in string constants; user-facing text without them and text built at run time are not detected.
- The rule against negative tests about later features (a test asserting that something a later feature adds does not exist yet) is written in the coding prompt and the reviewer checklist only; no automated check enforces it.
- The `max_sentences` eval check splits after `.`, `!`, `?` or an ellipsis followed by whitespace. Ordinals and abbreviations (`3. May` in some languages, `e.g.`) count as sentence ends, and a sentence ending in a quote before whitespace is not split; scenarios set the limit with that in mind.
- The `- Status: proposed` content check for new ADRs runs only in `guard_edit` (Write and Edit tools). An ADR written through the shell, or changed to `accepted` later in the same draft, passes the hooks and the lifecycle integrity check as a planner path; the owner's gate 1 review catches it.
- Before gate 2 the integrity check is lenient for the planner's paths on the change branch. A coding agent could edit an acceptance test there without failing CI; coding agents do not run before gate 2 (the loop reads gate 2 from the record) and the hooks block them, and gate 2 re-locks after the owner's review.
- `cat`, `head` and `grep` are allowed in unattended sessions and can read files that the `Read(...)` deny rules protect (such as a stray `.env`); no secrets should exist in the working tree in the first place (INV-006).
- After gate 2 the integrity check is strict, so a reviewer's `review.md` written after gate 2 needs the owner's re-lock (for example at `change.py close`).
- The ask rules for owner-only commands match the command text (a doubled space or a quoted subcommand gets past them); the scripts still require `HARNESS_ROLE=owner`, and the lock check catches unreviewed edits. Direct edits of `harness/approvals.json` and `harness/protected.lock` ask for confirmation through `Edit(...)` rules.
- The inline-Python write check in `guard_bash` treats a string with inner whitespace as prose, not a path, so a protected path that itself contains a space is not checked there; the integrity lock and `stop_check` still catch the change.
- Coding sessions may run the product command line (`uv run <package> *`). That runs agent-written code outside pytest and therefore outside the network guard of `tests/conftest.py`; `guard_bash` sees only the command, not what the code does. Today the product has no side effects; INV-011 governs them when they arrive.
- A command that reaches the owner-only scripts without naming them (an alias, a wrapper script) is not caught by the ask rules; the scripts themselves still require `HARNESS_ROLE=owner`.
- INV-011 (propose-and-confirm for external side effects) has no automated check yet; it gets one with the first side-effect adapter.
- `main` has no server-side protection: the repository stays private on a free GitHub plan, where branch protection and rulesets are not available. Nothing on GitHub stops a direct push, a force push or a merge with red CI; only the owner's practice does. Agents cannot push at all (deny rules, `guard_bash`), and CI reports every push.
- The `Harness-Lock` trailer is a known weakness: it is a convention checked by hooks and CI, not proof of the owner's approval. SSH-signing the owner's commits would not fix it while `change.py` signs with a key from the SSH agent, because an agent's `git commit` could use the same agent and key. It becomes meaningful only with a confirmation on every signature (Secretive with Touch ID, the 1Password SSH agent, `ssh-add -c`); backlog idea F001.
- Acceptance tests can be wrong. The question channel is the escape hatch, not editing the test.
- LLM behavior is probabilistic; evals reduce risk, they do not prove correctness.
- `copier update` deletes a file that the previous template version rendered and the new one does not, even inside `_skip_if_exists` and even when the project changed it. The template therefore lists every product path it stopped rendering in `_exclude` (the skeleton up to 1.4.0). A template change that stops rendering another project file has to do the same.
- `copier copy --trust` and `copier update --trust` let the template run code on the owner's machine: the setup task on copy (`./init.sh --bootstrap`, which also runs `uv`), and anything a later template version adds to `_tasks` or `_migrations`. `--skip-tasks` on update turns tasks off; migrations it does not, and the template has none. Trusting a template version is trusting its authors, like installing a package.
- The `/h:` commands fall back to another Python 3.12 or newer when `.venv` is missing. A machine with neither (and without uv) gets only the launcher's own message `Next: ./init.sh`; macOS's `/usr/bin/python3` (3.9) is too old and is skipped.
- Reported cost on a subscription is an estimate.
- How `claude -p` reports a usage limit is not documented; the detector matches the documented interactive wording and older forms in every channel. An unrecognized limit counts as an ordinary failed session (its text is kept as `error_text` in the session record for diagnosis). The reset clock time has no time zone in the message and is read as local time (a fixed offset, so across a daylight saving change the wait can be one hour off, costing one extra limited session).
- The dirty-tree exception compares HEAD and the set of uncommitted paths with the interrupted session's record. An edit the owner makes after the stop to a file that is already in that set is not detected and is continued by the next session.
- The live view relies on the `stream-json` event format (`assistant` messages with `tool_use` blocks). If it changes, the live line degrades; the verify decision does not depend on it.
- The harness assumes one owner and one loop at a time.

## 13. Template setup and updates

The harness (everything outside the project state below) comes from a Copier template. `.copier-answers.yml` records the template source (`_src_path`) and version (`_commit`); never edit it by hand.

Project state is created once by `copier copy` and never overwritten by `copier update`: `harness/approvals.json`, `harness/protected.lock`, `harness/questions.md`, `progress.md`, `feature_list.json`, `specs/` (except `README.md` and `_conventions.md`), `changes/NNNN-*`, `config/architecture.toml`, `src/orderguard/`, `tests/acceptance/`, `tests/features/`, `evals/scenarios/`, `evals/fixtures/`, `evals/baseline.json`, `README.md`, `LICENSE`, `uv.lock`, logs and state.

### A new project: one command

```
copier copy --trust --vcs-ref vX.Y.Z <template> <folder>
```

The template has one Copier task, which runs on `copier copy` only: `./init.sh --bootstrap`. It runs `git init -b main` when there is no repository, makes the first commit (`Initial import from agent-harness-template`) when there is none, runs the normal `./init.sh` steps (Python through uv, `uv lock`, `.venv`, runtime folders, git hooks), then the owner's first adoption (`HARNESS_ROLE=owner harness/adopt.py --bootstrap`, the commit `harness: initial adoption of template vX.Y.Z`) and the doctor. `doctor.py` and `check_all.py` are green right after the copy; the next step is `/h:status` in Claude Code.

- Copier refuses to copy a template with tasks without `--trust`. `copier copy --skip-tasks --vcs-ref vX.Y.Z <template> <folder>` copies without running anything; its message names the one command that does the same: `cd <folder> && ./init.sh --bootstrap`.
- `--bootstrap` is safe to repeat: every part checks whether it is done. When it stops (no uv, no network, no git identity for the first commit), the copy keeps the project and prints the command to repeat.
- `adopt.py --bootstrap` adopts only a fresh copy: it does nothing when the version is already adopted and refuses when the project was adopted before, so it never adopts an update.
- Until the setup is done, the `/h:` commands still work: they run the harness scripts through `harness/bin/py` (`.venv/bin/python`, else another Python 3.12 or newer on `PATH` or known to uv; the scripts need only the standard library), and `/h:status` ends with `Next: ./init.sh --bootstrap` (no repository or no commit) or `Next: ./init.sh` (no `.venv`) and explains why.

### Updating the harness

The owner updates the harness in a plain terminal, on a clean tree:

```
git switch -c harness/update-vX.Y.Z
copier update --trust --skip-tasks --defaults --vcs-ref vX.Y.Z
git diff
./init.sh
HARNESS_ROLE=owner .venv/bin/python harness/adopt.py
.venv/bin/python harness/check_all.py
```

- An update runs no task and commits nothing: the setup task's condition is `copier copy` only, and `--skip-tasks` turns tasks off for the update as well. `--trust` is still needed, because Copier refuses to update a project whose template has tasks without it, even with `--skip-tasks`. The owner reviews the diff and runs `adopt.py` without `--bootstrap`.
- `copier update` merges the template's changes into the files the template owns (3-way merge). A harness file changed locally can conflict; Copier leaves conflict markers, and the owner resolves them before adopting.
- `./init.sh` runs `uv lock`, which keeps the project's pins and adds what the template added to `pyproject.toml`.
- `harness/adopt.py` (owner only) refuses while conflict markers or `*.rej` files remain or when project state differs from the lock, shows every protected file that changed, re-locks, records the version in the lock (`template`) and commits with the trailers `Harness-Lock: owner` and `Harness-Template: vX.Y.Z`. Until then `doctor.py` warns that the template is not adopted and `check_all.py` fails the integrity step.
- After the first copy, `./init.sh --bootstrap` makes the initial adoption commit the same way (`adopt.py --bootstrap`).

### Updating from 1.4.x or earlier to 2.0 (major)

2.0.0 is a major release: the update needs two manual steps from the owner, restoring `[project.scripts]` and declaring the architecture in `config/architecture.toml`; `adopt.py` and the architecture tests refuse until both are done. Up to 1.4.0 the template fixed the product's shape (`app > scheduler > agent > usecases > domain`, `infra`, LLM parts always on). Since 2.0.0 the project declares it in `config/architecture.toml`, which the update creates empty. Before adopting:

1. Keep the product's files: the update does not touch `src/orderguard/` (the old skeleton paths are excluded in the template), but it removes the `[project.scripts]` entry the old template rendered from `pyproject.toml` when the project never changed it. `adopt.py` refuses until the entry is restored.
2. Declare the existing layers in `config/architecture.toml`. `adopt.py` and `doctor.py` list every package in `src/orderguard/` that is not declared, and a hint when prompt files or an eval target show LLM use. A product that kept the old structure and calls an LLM declares:

   ```toml
   [layers]
   order = ["app", "scheduler", "agent", "usecases", "domain"]
   adapters = "infra"
   pure = ["domain"]
   testing = "testing"

   [llm]
   enabled = true
   ```

   An unused old skeleton package (for example an empty `scheduler/`) can be deleted instead of declared.
3. `[tool.importlinter]` in `pyproject.toml` loses the four old contracts in the merge; `checks/layers.py` derives the same contracts from the declaration above (`--print` shows them). Contracts the project added itself stay and keep running.
4. Then `./init.sh`, `adopt.py` and `check_all.py` as above.
