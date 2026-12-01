# Developer guide

You work only in Claude Code. You need one command: **`/h:status`**. It shows where the current change stands, and its last line is always `Next: <command>`. Run that command, then `/h:status` again.

Start Claude Code as the owner in the project folder:

```
HARNESS_ROLE=owner claude
```

## Before the first change: setup

A project made with `copier copy --trust` is already set up: Copier ran `./init.sh --bootstrap` (git repository on `main`, first commit, `.venv`, git hooks, the owner's adoption of the template). A project copied with `--skip-tasks` (without `--trust`) is not, and a fresh clone has no `.venv`. `/h:status` then says so instead of failing; the `/h:` commands run on another Python 3.12 or newer until `.venv` exists:

| `/h:status` shows | Why | Run in a terminal |
|---|---|---|
| `Next: ./init.sh --bootstrap` | no git repository or no first commit yet | `./init.sh --bootstrap` (once; safe to repeat) |
| `Next: ./init.sh` | `.venv` is missing (a fresh clone, or a deleted `.venv`) | `./init.sh` |

Then `/h:status` again: `Next: /h:new ...` means the project is ready.

Agents (the planner and the coding loop) never run inside this session. Your approval starts them in a new Terminal window, and they work there while you read. Every command that records a decision or starts an agent asks you to confirm it first.

## The steps

| Step | Command | What happens | What to read | What to check | Next |
|---|---|---|---|---|---|
| 1. Open a change | `/h:new <slug> <request or path to a brief>` | Claude proposes a class (`fix`, `minor`, `major`, `harness`), you confirm it. The change folder and its branch `change/NNNN-<slug>` are created and the brief is saved. The planner starts in a new window: draft mode for `major` and `harness`, detail mode for `fix` and `minor`. | `changes/README.md`, section 1 (classes) | The class: a new area, integration, runtime dependency or invariant change is `major`. | `/h:status` |
| 2. Wait for the planner | `/h:status` | Shows the running planner. A planner that stopped unfinished is continued with `/h:plan`. | The planner window | Nothing yet. | what `Next:` says |
| 3. Gate 1 (`major`, `harness`) | `/h:proposal` | Lists the files to read, the planner's open questions and the gate 1 checklist. | `changes/NNNN-<slug>/brief.md`, `proposal.md`, `design.md`, new ADRs in `docs/adr/` | `changes/_templates/gate-checklists.md`, gate 1 | `/h:approve` |
| 4. Approve gate 1 | `/h:approve` | Shows what you approve. After you confirm, it records gate 1 in `harness/approvals.json`, commits, and starts the planner in detail mode in a new window. | | That `/h:proposal` showed what you expect. | `/h:status` |
| 5. Gate 2 | `/h:spec` | Lists new and changed requirements, acceptance tests with their `@pytest.mark.req` markers, features, changes in `config/`, reviewer findings, the `validate` result and the gate 2 checklist. | `specs/`, `tests/acceptance/`, `config/`, `changes/NNNN-<slug>/review.md` | `changes/_templates/gate-checklists.md`, gate 2 | `/h:approve` |
| 6. Approve gate 2 | `/h:approve` | Shows what you approve. After you confirm, it records gate 2, re-locks the protected files, commits, and starts the coding loop in one new window and `status.py --watch` in another. | | You are ready for the loop to run now. | `/h:status` |
| 7. While it builds | `/h:status` | Features done, blocked, the running session. | The status window | Nothing; the loop verifies each feature. | what `Next:` says |
| 8. Questions | `/h:questions`, then `/h:answer <Q-ID> <text>` | Shows the open questions from the agents. Your answer is recorded in `harness/questions.md`, the features the question blocked go back to `todo`, and it is committed. | `harness/questions.md` | That the answer decides the question. | `/h:status` |
| 9. Build again | `/h:build` | Starts the coding loop again in a new window (after a stop, or after you answered a question). | | | `/h:status` |
| 10. Close | `/h:close` | After you confirm, closes the change (all features done, `trace` and `check_all` green, status `implemented`). Shows the PR text and the exact `git push` and `gh pr create` commands. You run those yourself. | The PR text in `harness/state/pr-NNNN.md` | The PR summary matches the change. | merge the PR, then `/h:merged` |
| 11. Merged | `/h:merged` | After you confirm, records the final status `merged` with a commit on the change branch. | | That the PR is really merged. | `git switch main` |

Other commands: `/h:help` (this page), `/h:plan` (start or continue the planner), `/h:review` (reviewer on the branch diff), `/h:implement` (build one feature interactively, like a coding session), `/h:idea`, `/h:ask`, `/h:adr`.

## Why your approval starts the agents, not an agent

- **The gate is the decision point.** Gate 1 decides what and why; gate 2 freezes the exact behavior. Starting the next agent right after the approval removes the step where you went to a terminal and typed a script name, a role and a path.
- **An agent never starts another agent.** `plan.py` and `run_agent_loop.py` refuse to run inside Claude Code. `launch.py` is owner only, the Bash guard blocks it for every agent role, and Claude Code asks you before it runs (the same `permissions.ask` rule as `change.py approve`). The only way to start an agent is a command you confirm.
- **The new window starts clean.** Terminal starts the window's shell itself, so it does not inherit the Claude Code session. The command line also removes the session markers and sets `HARNESS_ROLE` itself. Agent windows run under `caffeinate -i`, so the Mac stays awake.
- **Without macOS, or with `auto_start = false`** in `[tool.harness]` (or `--no-start`), nothing starts: the exact command is printed, and you run it in a terminal outside Claude Code.
