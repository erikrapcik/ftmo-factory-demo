# Harness changelog

The ratchet log of the development harness: what was added or removed, and why. Every `harness` change adds an entry and bumps `harness/VERSION`. When the same failure happens twice, a check is added here; when a check no longer earns its cost, its removal is recorded here too.

Since 1.3.0 the harness is distributed as a Copier template; each version here is a template tag `vX.Y.Z`. Change numbers in entries up to 1.2.0 refer to the repository the harness was extracted from, not to this project's `changes/`.

## 2.2.0 (template release, 2026-12-01)

A new project is usable after one command. The first real use of 2.1.0 needed four manual steps after `copier copy` (`git init` and the first commit, `./init.sh`, `adopt.py`), and `/h:status` failed before them with `no such file or directory: .venv/bin/python`.

- **Setup on copy.** `copier.yml` has one task, `./init.sh --bootstrap`, with the condition `_copier_operation == 'copy'`. `copier copy --trust --vcs-ref vX.Y.Z <template> <folder>` therefore leaves a project with a `main` branch, two commits (`Initial import from agent-harness-template`, `harness: initial adoption of template vX.Y.Z`), `.venv`, git hooks, and green `doctor.py` and `check_all.py`. A failed setup keeps the project (Copier would delete it) and prints the command to repeat. `_min_copier_version` is now 9.6, the first version with `_copier_operation`.
- **Without `--trust`.** Copier (9.19) refuses to copy a template with tasks unless it gets `--trust` or `--skip-tasks`. `copier copy --skip-tasks` runs nothing, and its message names one command, `cd <folder> && ./init.sh --bootstrap`, which does the same as the task. Copier decides this, not the template: plain `copier copy` without either flag stops with Copier's "unsafe feature: tasks" message and creates nothing.
- **`init.sh --bootstrap`**: `git init -b main` if there is no repository, the first commit if there is none, the normal `init.sh` steps, `HARNESS_ROLE=owner harness/adopt.py --bootstrap`, the doctor. Safe to repeat.
- **`adopt.py --bootstrap`**: the first adoption of a fresh copy only. It implies `--yes`, does nothing when the version is already adopted, and refuses when the project was adopted before.
- **Updates adopt nothing automatically.** Copier renders three times during `copier update`, all with `_copier_operation == 'update'`, so the task never runs on an update. It cannot run through `--bootstrap` either, because `adopt.py --bootstrap` refuses on an adopted project. The owner reviews the diff and runs `adopt.py` as before. The update command is now `copier update --trust --skip-tasks --defaults --vcs-ref vX.Y.Z`. Copier refuses to update a project whose template has tasks without `--trust`, even with `--skip-tasks`. `--skip-tasks` keeps tasks off whatever a later template's condition says.
- **`/h:` commands before setup.** The commands run the harness scripts through `harness/bin/py`. It uses `.venv/bin/python`, or else the first Python 3.12 or newer on `PATH` (`python3.13`, `python3.12`, `python3`) or known to uv. macOS's `/usr/bin/python3` 3.9 lacks `tomllib` and is skipped. Every `flow.py` view first checks the setup and, instead of failing, ends with `Next: ./init.sh --bootstrap` (no repository or no commit) or `Next: ./init.sh` (no `.venv`), with a `Why:` line. `flow.py answer` refuses with the same text. With no usable Python at all, the launcher prints the same `Next:` line itself. `guard_bash` treats `harness/bin/py` as a Python interpreter (`-c` writes, owner-only scripts). `settings.json` allows the read-only `flow.py` views and `backlog.py` through the launcher as well.
- Tests. `tests/harness/test_setup_views.py` covers `/h:status` and every view without a repository, without a commit and without `.venv`, `answer` before setup, the launcher without any Python and with a Python older than 3.12, the preference for `.venv`, and that the commands and permission rules use the launcher. Template tests: `copier copy --trust` alone gives a committed, adopted project with green doctor and `check_all` (`tests/test_generated_project.py`). `--skip-tasks` names one command, and that command gives the same files and commits and a green project. Bootstrap is safe to repeat. Updates (from v1.4.0, and on a project that has the task, with `--trust` alone and with `--trust --skip-tasks`) run no task, commit nothing and leave the lock at the old version. Copier refuses an update without `--trust` (`tests/test_setup.py`, `tests/test_update.py`).

Updating from 2.1.x: add `--trust` to the `copier update` command (`docs/harness.md`, section 13). No other manual step. Existing projects are set up already; `harness/bin/py` and the new `/h:` command lines arrive with the update.

## 2.1.0 (template release, 2026-12-01)

The developer interface. Used as a developer, the flow was unusable: after every gate the owner had to go to a terminal and start `plan.py` or `run_agent_loop.py` with the right role and paths, and between steps remember instructions nobody had written down. Now the developer works only in Claude Code, knows one command, `/h:status`, which always ends with the next one, and an approval starts the next step itself.

- **The approval is the trigger.** `harness/launch.py` (owner only) opens a new Terminal window on macOS (`osascript`, Terminal `do script`) in the project folder and runs one line there: `cd <project> && env -u CLAUDECODE -u CLAUDE_CODE_CHILD_SESSION ... HARNESS_ROLE=<role> [caffeinate -i] .venv/bin/python harness/<script>`. `change.py new --brief TEXT|PATH` saves the brief as `changes/NNNN-<slug>/brief.md` and starts the planner (draft mode for `major` and `harness`, detail mode for `fix` and `minor`); `approve --gate 1` starts the planner in detail mode; `approve --gate 2` starts `run_agent_loop.py` and, in a second window, `status.py --watch`. The decision is committed first; a failed start never undoes it.
- **Turning it off.** `--no-start` on `new` and `approve`, `[tool.harness] auto_start = false` (new key, default `true`) or `HARNESS_AUTO_START=0` print the exact line instead of starting it. So does any platform other than macOS, a missing `osascript` or a failing one.
- **Clean window, verified.** Terminal starts the window's shell itself, so the window does not inherit the Claude Code session. Verified on macOS 26 from a Claude Code Bash call with `CLAUDECODE=1` and `CLAUDE_CODE_CHILD_SESSION=1` set: a window opened without the `env -u` prefix had no `CLAUDE*` variable and no `HARNESS_ROLE`, and the line `launch.py` builds left only `HARNESS_ROLE=owner`. `osascript` itself also runs without the markers. The prefix stays so the printed line is safe in an IDE terminal too.
- **Security unchanged.** `launch.py` is owner only, `guard_bash` blocks it (and `flow.py answer`) for agent roles, and `permissions.ask` covers `launch.py` and `flow.py answer` like `change.py approve`. `plan.py` and `run_agent_loop.py` still refuse to run inside Claude Code. An agent reaches a start only through an owner command that the human confirms.
- **`harness/flow.py`**: the developer's view of a change. `status` ends with `Next: <command>`, derived only from recorded state (branch, `approvals.json`, `proposal.md`, features, questions, planner session log, live state); `proposal` and `spec` print the gate 1 and gate 2 review packs; `approve`, `build`, `plan` and `merged` print what would happen and the exact `Run:` command; `questions` lists open questions; `answer Q-NNN TEXT` (owner only) records the owner's answer, sets the features that question blocked back to `todo` and commits both; `pr` writes the PR text to `harness/state/pr-NNNN.md` and prints the exact `git push` and `gh pr create` commands, which the developer runs.
- **Slash commands, one per step** (`.claude/commands/h/`): `/h:new`, `/h:plan`, `/h:proposal`, `/h:spec`, `/h:approve`, `/h:questions`, `/h:answer`, `/h:build`, `/h:close`, `/h:merged`, `/h:status`, `/h:help`. Each inserts the output of `flow.py` and the model passes it on unchanged. A decision appears as a `Run:` line that the model runs exactly, behind the owner's confirmation. Renamed: `/h:change` is now `/h:new` (it opens the change with a brief and starts the planner instead of drafting the proposal in the session), and `/h:next` is now `/h:implement` (it builds one feature interactively; "next" now means the `Next:` line). `/h:review`, `/h:adr`, `/h:ask` and `/h:idea` are unchanged.
- **Gate checklists** live in one file, `changes/_templates/gate-checklists.md`; `/h:proposal` and `/h:spec` read them from there.
- **`docs/developer-guide.md`**: one page for a developer who sees the harness for the first time (step, command, what happens, what to read, what to check, next step), and why the approval starts the agents, not an agent.
- Tests (`tests/harness/test_launch_flow.py`): a fake `osascript` checks the command line of every trigger, the clean environment, `--no-start`, `auto_start = false`, the fallback outside macOS and on failure, and that `launch.py` is owner only; `/h:status` gives the expected `Next:` line for every state; every command named in the developer guide and in `flow.py` exists; no command runs an owner decision while it expands. Harness tests set `HARNESS_AUTO_START=0`, so no test opens a window.

Updating from 2.0.x: no manual step, but two behavior changes to know:

- **`approve` starts the next step after the update.** `auto_start` defaults to `true`, so `change.py approve` (and `new` with a brief) opens a Terminal window and starts the planner or the coding loop right after recording the decision. This is deliberate: the approval is the trigger, and a default of `false` would keep the old manual flow for everyone who does not find the key. A project that wants the old behavior sets `auto_start = false` under `[tool.harness]`; the exact command is then printed instead.
- **`/h:change` and `/h:next` are renamed without aliases** to `/h:new` and `/h:implement`. No project used the template when 2.1.0 was released, so there was nobody to protect, and aliases would keep two names for one step in a command set whose point is one obvious command per step. `/h:next` in particular would be confused with the `Next:` line of `/h:status`. `copier update` deletes the old command files.

## 2.0.0 (template release, 2026-11-30)

Major release (README, versioning): configuration that the template rendered is removed (the fixed `[tool.importlinter]` contracts, `[project.scripts]`, the `adapter_package`, `clock_modules` and `random_modules` defaults in `[tool.harness.architecture]`), and the product's shape moves into project state. Updating a 1.4 project takes two manual owner steps before `adopt.py`: restore the product's `[project.scripts]` entry, and declare the existing architecture in `config/architecture.toml` (`docs/harness.md`, section 13).

The harness no longer assumes the product's shape. Generating a second product (a library and command line that checks trades against risk rules, with no LLM and no scheduler) showed that the skeleton carried the first product's structure: fixed layers `app > scheduler > agent > usecases > domain`, `infra`, and the LLM parts always on.

- `config/architecture.toml` (project state, never changed by `copier update`) declares the product's architecture: `[layers]` `order`, `adapters`, `pure`, `testing`, and `[llm] enabled`. `harness/architecture.py` reads it for every script and check. The template ships it empty.
- The product skeleton is only the package and `testing`; no `app`, `infra`, `agent`, `scheduler` and no `[project.scripts]`. The first change of a product proposes the architecture (an ADR and the declaration in `design.md`, planner draft mode), writes the file in detail mode, and the owner approves it at gate 2. `config/**` already had exactly these permissions.
- Every package in `src/<package>/` must be declared (new architecture test, `change.py validate`, `doctor.py`): an undeclared package would escape every import contract. An empty declaration with an empty package passes.
- `harness/checks/layers.py` derives the import-linter contracts from the declaration and runs them (check_all step `imports`, verify static step `layers`); `--print` shows them. The fixed contracts are gone from `pyproject.toml`; contracts a project adds itself under `[tool.importlinter]` still run. Declared layers that do not exist yet are left out until a feature creates them.
- LLM use is one switch, `[llm] enabled`. Without it INV-009, INV-010 and INV-013 are not active: the `prompts` and `evals` steps of `check_all.py` are not registered, `verify_feature.py` refuses features with eval scenarios, prompt files are not allowed in the package, and an LLM SDK import anywhere fails. The parameters stay where they were (`prompts_dir`, `llm_packages`, `[tool.harness.evals]`). The evals files ship with every project.
- The "domain is stdlib only" rule applies to the declared `pure` layers; the adapter package, clock and random modules derive from `adapters`. The non-code file rule is split: package contents (core) and prompt front matter (INV-013).
- INV-007 refers to the declaration; INV-009, INV-010 and INV-013 keep their IDs with "Not active until config/architecture.toml declares LLM use". ADR 0004 is amended instead of adding a numbered ADR, so template ADRs never collide with a project's own numbering.
- Context packs show the declared architecture; the coding, initializer, planner and reviewer prompts refer to it instead of fixed layer names.
- Update safety: `copier update` deletes files that the old template version rendered and the new one does not, even inside `_skip_if_exists` and even when the project changed them. The old skeleton paths are listed in `_exclude`, so an update leaves the product's `src/` untouched. `adopt.py` refuses when the merge removed `[project.scripts]` entries, and lists packages the declaration does not name and signs of LLM use. Migration steps: `docs/harness.md`, section 13.

## 1.4.0 (template release, 2026-11-30)

Findings from the first long unattended runs, made generic for every project on the template.

- `harness/audit.py <change>`: Markdown audit report of a change: harness version it was built with (`Harness-Template` trailer and lock), gates with time and who recorded them, features, agent sessions (role, session id, model, turns, cost, outcome), commits with trailers, verification results, reviewer findings and questions. Session records now carry the model.
- Security scan: `harness/checks/security_scan.py` runs bandit on the product source; findings at `security_severity` (default high) block `verify_feature.py` and `check_all.py`. `verify_feature.py` also runs the secret scan.
- Diff size cap: `verify_feature.py` sums the added and deleted lines of the feature's own `<ID>:` commits; over `max_diff_lines` (default 600, 0 turns it off) the feature must be split. The loop then writes a "split the feature" question and blocks the feature at once instead of retrying; the cap is never raised automatically.
- No negative tests about the future: the coding prompt forbids asserting that something a later feature adds does not exist yet; the reviewer reports such tests as major. This is a written rule only, with no automated check yet (ratchet candidate).
- Loop: before each session the regression set runs; red together with an open question stops the loop at once (`red_regression_with_open_question`); red without questions is handed to the session as its first task.
- `plan.py`: subagents run in the foreground only (hook `guard_agent` blocks `run_in_background` for agent roles); a session that failed, hit the turn limit or left a detail change not ready for gate 2 is logged as unfinished, prints no gate hint and can be resumed with `--change NNNN --continue` (also on the tree it left).

## 1.3.0 (template release, 2026-11-30)

The harness becomes a Copier template, so every project that uses it pulls improvements with `copier update`.

- Template variables: project name, package name, description, Python version, owner name. No product name is hard-coded in harness code: the package comes from `[tool.harness]` or `[project].name`, the Python version from `.python-version`.
- Project state (gate record, lock, questions, progress, feature list, specs, changes, product source and tests, `uv.lock`) is created empty on copy and never overwritten on update.
- `harness/adopt.py` (owner only): re-lock after a copy or update, refuse conflicts and changed project state, record the template version in the lock and in a `Harness-Template` trailer. `doctor.py` warns while an update is not adopted.
- `init.sh` runs `uv lock` (the lock file belongs to the project) and checks the Python version from `.python-version`.
- The copy catalogue rule of the architecture tests is configurable (`copy_letters`, off when empty) instead of fixed to one language; the private denylist moves to `~/.config/agent-harness/denylist.txt`; the IBAN pattern covers every country.
- Section 13 of `docs/harness.md` describes template updates.

## 1.2.0 (change 0008-loop-resilience, 2026-11-29)

Preparation for the long unattended run of change 0006.

- A harness test depended on the repository's own `harness/questions.md` (the toy repository copied it), so the first real question on a change branch turned it red. Toy repositories now get only the header.
- Usage limits of the subscription: a session ended by the limit no longer counts as a failed attempt or a stall and never blocks a feature. The loop and `plan.py` wait for the reset (or back off 15, 30, 60 minutes) within `HARNESS_MAX_WAIT`, then continue the interrupted work in a fresh session; a dirty tree is accepted only after such a logged interruption.
- Progress: streamed sessions (`stream-json`), a live line with the last agent action, a summary after each session, a silence warning, `harness/status.py --watch`, macOS notifications, one stream log per session, and `caffeinate -i` advice.

## 1.1.0 (change 0007-prep-product-v2, 2026-11-29)

Preparation for the product's v2 (change 0006), found while drafting it.

- `stop_check` judged files added since the lock as existing, so it blocked the planner's new proposed ADRs that `guard_edit` had allowed (Q-002), and it judged removed files as new, so a planner could delete an existing ADR unnoticed by the Stop hook. It now uses the same rule as `integrity.py`.
- The planner prompt asked for a row in `docs/adr/README.md`, which the planner may not write (Q-001). The planner now lists index rows in the proposal and the owner adds them when accepting the ADRs.
- New permission rows: `config/**` (behavior configuration, written by the planner on a change branch, locked and frozen for coding agents at gate 2) and `deploy/**` (written by coding agents).
- Architecture rules: no Slovak string literals outside the copy catalogue modules, and a module size limit (300 lines, exceptions only with an ADR). JSON Schema files are allowed in `schemas_dir`.
- Eval check types for structured model output: `json_eq`, `json_list_has`, `json_list_len`, plus `max_sentences` and `no_dashes` (taken from the legacy scenarios used as reference).

## 1.0.1 (change 0005-inputs-product-v2, 2026-11-29)

- Input material for the product's v2 in `docs/inputs/` (the owner's requirements and a legacy specification as reference).
- `ruff`, `pyright`, `pytest` and the long dash test skip `docs/inputs/`; the secret and personal data scan still covers it. The owner replaced two real names in the legacy material before the commit.
- The pre-commit hook passes `--force-exclude` to ruff: files passed explicitly ignored the configured excludes, so the first commit of the input material was refused.

## 1.0.0 (change 0004-handover, 2026-11-28)

Handover of the development harness: README, final operating manual and this changelog. From 1.0.0 on, every harness change bumps the version (patch for fixes, minor for new mechanisms, major for changes to the workflow contract).

- The Stop hook used the strict integrity check for the owner and undeclared sessions, so planner edits pending gate 2 were reported as problems (found while drafting this change); it now uses the lifecycle-aware rule like the pre-commit hook and CI.
- F002 Direct edits of `harness/approvals.json` and `harness/protected.lock` ask for confirmation, for the owner too.
- F003 `change.py close` prints a PR description that fits the change, with session statistics.
- F007 `guard_bash` no longer treats prose that names a path as a write target (it blocked the 0002 planner).
- F008 Hook tests no longer write into the real `harness/logs/`; a session-level check guards it.
- F011 `session_start` prints the local time (both 0002 loop sessions guessed 23:59).
- F012 Unattended coding sessions may run the product command line.
- F013 The loop reports `change_complete` before the session limit.
- Implemented ideas are retired at `change.py close` (status `retired`, the change recorded); entries are never deleted, so feature IDs are never reused (gate 2 review: deleting them broke `validate` and freed IDs that commits already used).

What the bootstrap taught (0.1.0 to 1.0.0):

- Every real run found something the self-tests had not: CI variables leaking into tests (0001), the integrity lock blocking the planner before gate 2 (0001), a shell allowlist missing the first command of the initializer prompt (0003), a `uv run *` rule that let any program run (0003 review). Dogfooding on a small change before the large product change paid for itself.
- The reviewer subagent found a major issue in each harness change (0001: `close` impossible after gate 2; 0003: `uv run *`). Reviewing before gate 2 stays mandatory.
- Fixing the harness through its own change workflow (gates, record, relock) was slower than editing in place, and every time it produced a test that would catch the problem again.

## 0.1.2 (change 0003-loop-shell-access, 2026-11-27)

Found by the first real initializer session (change 0002): its first command `./init.sh` was refused because the unattended allowlist did not contain it, and the agent concluded that the shell was unavailable.

- The shell allowlist of unattended sessions is data per role (`agent_session.SHELL_COMMANDS`) and contains `./init.sh` for initializer and coding.
- The coding and planner prompts have a "Shell commands" section: the allowed forms, one command per call, no `cd`, and that a refusal refuses only that command.
- A ratchet test fails when a prompt names a command its role may not run, or when the prompt's list and the allowlist differ.
- Gate 2 review: `uv run *` allowed any program in unattended sessions and `guard_bash` only saw `uv`; the allowlist is narrowed to the project tools, and `guard_bash` checks the program behind `uv run` and `sh -c`, and refuses `uv run --with`, `find -exec`/`-delete`/`-fprint`, `git branch` ref changes and `--output`.

## 0.1.1 (change 0001-ci-env-isolation, 2026-11-27)

Found by the first PR through the harness (the bootstrap PR's CI failed in the pull request run only) and by the first `change.py new`:

- Self-tests run every subprocess with `clean_env()`: all variables the harness reads are removed and the private denylist points to an empty file (INV-012). A ratchet test fails when harness code reads a variable `clean_env()` does not remove.
- Gate approvals live in the protected `harness/approvals.json`, written only by the owner's lifecycle commands; `proposal.md` holds a derived copy checked by `validate`.
- The integrity check is lifecycle-aware (`--lifecycle`): before gate 2, planner edits on the change branch are pending instead of failing the pre-commit hook and CI; `main` is always strict; CI branch resolution is one tested function.
- `change.py approve` re-locks at gate 1 too, and the final-state commands re-lock.
- Owner-only commands always ask for confirmation (`permissions.ask`).
- The prompts-location architecture rule considers only files git does not ignore (Finder `.DS_Store` files in `src/` failed it).
- The skeleton change is `0002-skeleton`.

## 0.1.0 (change 0000-harness, 2026-11-27)

Bootstrap of the development harness (milestones M0 to M7). Sources of truth, roles and permission matrix, fail-closed hooks, verify script, integrity lock, change workflow with gates, traceability, context packs, unattended loops and prompts, quality gates, git hooks, CI, eval framework, and self-tests for all of it.

Checks added during the bootstrap because a first attempt showed the need:

- `guard_edit` resolves symlinks and blocks writes outside the repository (a symlink inside `src/` could point at `INVARIANTS.md`; `~/.claude/settings.json` could disable hooks).
- `.claude/settings.local.json` is protected and checked for `disableAllHooks` by `doctor.py` and `stop_check` (it is gitignored, so the integrity lock cannot see it).
- `guard_bash` blocks starting `claude` and `--dangerously-skip-permissions` (a nested session would run without the project hooks).
- Loops refuse to start inside Claude Code (`CLAUDECODE`, `CLAUDE_CODE_CHILD_SESSION`).
- Front matter list items stay strings, so ADR numbers such as `0001` keep their leading zeros (found when writing change 0000).
- `pr_gate.py` also runs `change.py validate` (it accepted change 0000 while validate failed).
- The e-mail pattern of the personal data scan ignores `git@` remotes and escape sequences (two false positives on its first run).
