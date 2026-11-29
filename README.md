# dev-loop

dev-loop is a Claude Code plugin. It lets one orchestrator run development
work the way a small team does. Each phase has an owner: a planner, a
builder, a tester, a reviewer, and a documenter. Each phase also has a
defined exit condition. The main thread is the conductor. It commands and
directs the work. Heavy work goes to an agent by role. A hook-enforced loop
makes four common failure patterns hard to trigger in the session.

For a project with many slices in flight, the `dev-loop` skill runs one live
orchestrator session with slice runners as its subagents. See "Project loop: one
orchestrator, slice runners" near the end.

## How to use this

Use dev-loop inside a Git repository that you open with Claude Code. Start with
a small, reversible change on a feature branch.

### 1. Install the plugin

Add the GitHub repository as a marketplace, then install the plugin:

```bash
claude plugin marketplace add louiskeep/dev-loop
claude plugin install dev-loop@cam-dev-loop
```

To test a local clone, add its absolute path instead:

```bash
claude plugin marketplace add /absolute/path/to/dev-loop
claude plugin install dev-loop@cam-dev-loop
```

Start a new Claude Code session after installation. The new session loads the
conductor instructions and hooks.

### 2. Configure the project

Create `.loop-config.json` in the project root. Set the real paths for the
project's roadmap and shipped log.

```json
{
  "protected_branches": ["main", "master"],
  "roadmap_paths": ["docs/ROADMAP.md"],
  "shipped_log_paths": ["docs/RECENTLY-SHIPPED.md"],
  "codex_required_risks": ["R2", "R3"],
  "escape_hatch": false,
  "test_guard_mode": "warn",
  "test_guard_subagent_only": false
}
```

The default roadmap and shipped-log lists are empty. The docs-current check is
inactive until the project configures these paths.

Keep `test_guard_mode` set to `warn` during the first trial. Change it to
`block` only after the audit log is accurate for the project.

### 3. Ask the conductor to review the roadmap

Use a prompt such as this one:

> Use the dev-loop process. Review `docs/ROADMAP.md`, the shipped log, and the
> relevant code. Recommend the next smallest coherent slice. Show FRAME first:
> the goal, definition of done, boundaries, and risk rationale. Then write a
> PLAN with observable behavior, failure modes, acceptance tests,
> implementation steps, and verification requirements. Do not implement until
> I approve the plan. Keep the loop state current. Use an independent reviewer.
> Update the roadmap and shipped log before the final exact-commit gate. Ask
> before you push or merge.

The plugin does not use a special roadmap parser. The conductor reads the
roadmap, shipped history, project docs, and relevant code. It then proposes a
work slice and explains how to implement and verify it.

### 4. Initialize the slice

Agree on the risk level before you initialize the slice. Then run the state
command from the plugin clone:

```bash
python /absolute/path/to/dev-loop/hooks/loop_state.py \
  --repo /absolute/path/to/project \
  init \
  --slice first-dev-loop-trial \
  --risk R1 \
  --rationale "Bounded reversible change with limited blast radius"
```

Risk controls the required gates:

- R0 is trivial and reversible work.
- R1 is bounded and reversible work with limited impact.
- R2 includes security, privacy, schema, compatibility, architecture,
  concurrency, broad refactors, and controlled releases.
- R3 includes destructive or irreversible operations and consequential
  production changes.

The `init` command creates `.loop-state.json`. It also adds the state file to
the project's `.gitignore` file.

For R2 and R3 work, record the approved plan review:

```bash
python /absolute/path/to/dev-loop/hooks/loop_state.py \
  --repo /absolute/path/to/project \
  record-gate plan_review \
  --status green \
  --reviewer plan-reviewer
```

### 5. Run the development loop

The conductor moves the slice through these phases:

```text
FRAME -> PLAN -> DEVELOP -> SELF-CHECK -> VERIFY -> REVIEW
                                                |
                                             findings
                                               v
                                          REMEDIATE
                                               |
                                               v
                              SELF-CHECK -> VERIFY -> REVIEW
```

Prepare the roadmap, shipped log, and other durable docs before the final gate.
Include those changes in the commit that the reviewers inspect.

Commit the complete slice before the final review:

```bash
git add path/to/changed-file
git commit -m "Complete the approved slice"
```

Then complete the final gate and close-out:

```text
DOCUMENT PREP -> FINAL REVIEW -> GATE -> DOCUMENT CONFIRMATION
```

The final DOCUMENT confirmation checks that the durable docs match the gated
commit. If this step changes a file, the commit changed. Repeat SELF-CHECK,
VERIFY, REVIEW, and GATE on the new commit.

### 6. Record the independent gates

Record Dennis after his review of the exact commit:

```bash
python /absolute/path/to/dev-loop/hooks/loop_state.py \
  --repo /absolute/path/to/project \
  record-gate dennis \
  --status green \
  --reviewer dennis \
  --commit HEAD
```

For R2 and R3 work, record the Codex gate on the same commit:

```bash
python /absolute/path/to/dev-loop/hooks/loop_state.py \
  --repo /absolute/path/to/project \
  record-gate codex \
  --status green \
  --reviewer codex \
  --commit HEAD
```

Check the landing commit before a push or merge:

```bash
python /absolute/path/to/dev-loop/hooks/loop_state.py \
  --repo /absolute/path/to/project \
  check-merge \
  --landing HEAD
```

### 7. Push one command at a time

Push the gated commit with a plain Git command:

```bash
git push origin your-feature-branch
```

The guard rejects compound push or merge commands. A protected-branch update
also requires green gates on the exact landing commit.

For a first trial, use R1 work and keep server-side branch protection enabled.
The plugin supports the workflow, but it does not replace remote protection.

## The loop, phase by phase

```text
FRAME -> PLAN -> DEVELOP -> SELF-CHECK -> VERIFY -> REVIEW -- clean --> GATE -> DOCUMENT
                                                |
                                             findings
                                                v
                                           REMEDIATE
                                                |
                                                v
                                     SELF-CHECK -> VERIFY -> REVIEW
```

A finding from REVIEW returns through REMEDIATE, then SELF-CHECK and VERIFY
again, then back to REVIEW. GATE reads the evidence for the exact commit. It
does not repeat REVIEW.

### FRAME: state the problem

State the problem, the definition of done, the boundaries, the applicable
rulebooks, and the risk level. Check for reuse before you build. Exit
condition: an understood request and a recorded risk level, from R0 to R3.

### PLAN: write the approach

For R2 and R3 work, write the plan to a file. Get an independent plan
review before you build. Define the observable behavior, the failure
modes, and the acceptance tests before you build. A planner, a builder, or
another qualified contributor can write the tests. A later contributor
must not weaken an agreed acceptance test. Exit condition: the plan on
file, plus the required review evidence.

### DEVELOP: build the approved plan

Build the approved approach in small, recoverable slices. Keep the agreed
acceptance criteria. Record any approved change to a criterion. Send
independent or parallel work out at the same time, through the
`orchestrating-parallel-agents` skill, so the loop does not stall on one
thread. Exit condition: the intended behavior built, with the checks ready
to run.

### SELF-CHECK: the author's own pass

Read your own diff and the surrounding context before you hand the work
off. Run the checks that apply. Check the prose for truth and clarity, and
write down any known limits. Exit condition: evidence that an independent
reviewer can use.

### VERIFY: run and measure the tests

This is the testing step. Run the targeted tests and the project's
required tests. Then measure test strength on the changed units, through
the `verifying-changed-units` skill:

- line and branch coverage on the changed functions
- mutation testing on the costly changed units: security, money, and
  referential integrity

A green test suite is necessary evidence. It is not proof that every
property is tested. State what each check covers, and what it does not.
The `test_guard` hook watches this phase from the other side: it flags an
edit that loosens a protected test's assertion instead of fixing the code.
Exit condition: coverage numbers, mutation results, and a list of
failures, skips, and known limits.

### REVIEW: an independent reviewer reads the exact commit

An independent reviewer reads the exact commit, not the author. The
review checks the commit against the plan and the VERIFY evidence,
through the `running-the-gate` skill. dennis reviews first: a
fresh-context, adversarial review with findings by severity. P0 blocks
the merge. P1 needs a fix before merge. P2 is advisory. Each finding gets
a root-cause direction, not a ready-made patch. Exit condition: a verdict,
with its checked and unchecked scope stated.

### REMEDIATE: fix findings at the root

Fix each supported finding at its root cause, not at its symptom. Do not
weaken an agreed acceptance test to clear a finding. Change a test only
through a recorded, approved decision. Any change here returns to
SELF-CHECK, then VERIFY, then REVIEW again. The old gate is stale on the
new commit. Exit condition: findings resolved, accepted through a
recorded exception, or returned to the human for direction.

### GATE: sign off on the exact commit

For R2 and R3 work, add the Codex cross-model gate on the same commit
that REVIEW read. Codex reviews it. If Codex is down, the highest
available Claude model reviews instead, and the gate is never skipped.
GATE reads the exact commit, the VERIFY evidence, the review verdicts,
and the release or rollback readiness. It does not repeat REVIEW. It
consumes REVIEW's result. R3 work also needs explicit human authorization
right before the side effect takes place. The `gate_guard` hook enforces
this at the push or merge: it blocks the push unless `.loop-state.json`
shows a green gate on the exact landing commit. Exit condition: a clean
gate on the exact commit that is about to land.

### DOCUMENT: close the slice, update the roadmap

Update the docs and the records that the slice affects, through the
`documenting-the-slice` skill. Move the finished item off the roadmap.
Add it to the shipped log, dated, with the gate evidence. Update the
roadmap so it carries only the current work and the next-up work. Never
leave a finished item on the roadmap. Reconcile any plan whose status
line still trails the code. A slice is not done until its docs match
reality. The `done_claim_check` hook warns when a "done" claim skips this
step. Exit condition: current docs, or a recorded reason why none were
needed.

## Roles: the loop as a small team

The conductor is the one constant thread through every phase. It frames
the work, sets the risk level, and delegates each phase to the right tier
below. It also does the light work itself: small edits and the git
commands. It never builds and gates the same change.

| Role | Active phase | Who fills it |
|---|---|---|
| Researcher | Locating or understanding code or docs | The Explore agent, read-only |
| Planner | PLAN, for R2/R3 or new/unclear work | Top-tier model (Opus) |
| Builder | DEVELOP | Sonnet for routine work from an approved plan, and Opus for new or high-risk work |
| Reviewer | REVIEW | dennis: a fresh-context, adversarial reviewer (Opus) |
| Cross-model gate | GATE, for R2/R3 | Codex, or the highest available Claude model if Codex is down |
| Documenter | DOCUMENT | barry: mechanical sync on Haiku, judgment calls on Opus |
| Operator | Git and deploy commands | The conductor itself. An R3 side effect still needs human authorization first. |

Internal communication in the loop is a recorded handoff, not a chat
message. Each delegation names its tier reason. Each phase passes the
next one recorded evidence, not a verbal summary. dev-loop does not send
Slack messages or email itself. Status updates to a human are the
conductor's own job, in its own environment, on top of the loop that
dev-loop enforces underneath.

## What it enforces

The phases above are the intended path. This section covers the hooks
that catch a skipped step. The loop guards against four failure patterns:

1. A merge that skips an independent gate on the exact commit (a
   "self-certified done").
2. A fix that lands without a re-review on the new commit.
3. A risk level set too low, which skips required gates (R2 or R3 treated
   as R1).
4. A slice closed while the roadmap or shipped-log is stale (docs drift).

A PreToolUse hook, `gate_guard`, blocks a push or merge to a protected branch.
It blocks the push unless `.loop-state.json` shows green gates on the exact
landing commit. A Stop hook, `done_claim_check`, warns when a "done" claim
does not match a clean gate. A skill, `conducting-the-loop`, carries the
judgment steps that the hooks cannot decide. The dev-rules ship under
`rules/`.

Pushes and PR opens have their own two checks, for a project with a `project.json`
(the `devloop` loop). `devloop-install` writes a `pre-push` shim into each configured
repo. It runs `devloop/githooks.py`, which reads the refs git resolved and refuses a
delete, a tag that moves, a worker's tag or base-branch push, and a force push over
commits the clone never had. It covers only the project's GitHub remotes, so a push to a
node mirror is not checked. `<override_env>=1` lets a person, never a loop worker,
skip it. The `pr_gate` hook (PreToolUse on Bash, copied into the installed lib and
registered by hand in `~/.claude/settings.json`) denies `gh pr create` unless
`devloop-gate-pass` recorded the exact HEAD, and denies `--no-verify` in a configured
repo. A refused push is a stop, not something to work around.
The override variable and the receipt file name come from an optional `push_gate` block
in `project.json`: `override_env` (default `DEVLOOP_PUSH_OVERRIDE`) and `receipt`
(default `devloop-quality-gate`, a file in the git dir). A receipt name must end in
`-quality-gate` (`acme-quality-gate` is valid), so it cannot name a git file such as
`index`. The installer writes the variable name into the shim, so run `devloop-install`
again after changing it. It refuses a repo whose effective `core.hooksPath` (local,
global or system) is set, since git would skip the shim. In a configured repo, run
`gh pr create` by itself. The gate denies any shell joiner or substitution
(`;`, `&`, `|`, a newline, a backtick, `$(`, `<(`, or `>(`), even inside quoted text.
It ignores stream redirects such as `2>&1`. For a multiline body, use `--body-file`.

A sixth pattern is planning or coding from memory instead of the rules.
The `rules_gate` hook (PreToolUse and PostToolUse on Edit, Write and
MultiEdit) denies writing a plan (`docs/plans|specs/*.md`) or a source file in
a git repository until the session, or the subagent doing the writing, has
opened `rules/README.md` (the routing table), `00-universal.md`,
`development-loop.md` and `profiles/local-operations.md`, from `rules/` or the
canonical dev-rules directory. Creating a new source file also needs
`architecture.md`, which says where files go. It checks the transcript for
those reads, then caches the result for the session. After a plan is written, a
missing `Rules consulted:` line is fed back as a blocking reason. Set
`rules_gate_mode` to `warn` or `off` in `config.json` or a repo's
`.loop-config.json`; point `dev_rules_dir` at the canonical dev-rules checkout
(default `/home/cam/dev-rules`); add copies of the rules elsewhere with
`rules_dirs`.

A fifth failure pattern is test-weakening. Its own PreToolUse hook,
`test_guard`, watches edits to Edit, Write, and MultiEdit. A builder can
loosen an acceptance test to make the suite pass, then call the change
harmless. The hook is a heuristic. It counts direction, not meaning, over the
edit to a protected test file.

The hook finds four patterns:

- `check_metadata=True` removed, or flipped to `False`
- a `.equals(...)` parity assertion removed
- a strong assertion removed (`==`, `!=`, `.equals`, or `is`)
- a `skip`, `skipif`, or `xfail` marker added

The hook does not find these patterns:

- an assertion narrowed in place, for example `x == y` changed to
  `x.shape == y.shape`
- a wider `pytest.approx` tolerance
- a shorter `parametrize` case list

The hook counts raw text, so text inside comments and strings counts too.
This makes the count easy to trick: a commented-out `check_metadata=True`
can hide a real removal. The Edit tool shows only the changed part of the
file, so a moved assertion can look like a removed assertion. This is a
false positive in warn mode. These limits are why block mode is optional
per repo. Additive test writing never triggers the hook.

Each hit is recorded to `.loop-test-guard.log`, at the repo root. The log
includes the ID and type of the agent that made the edit, so a subagent's
shortcut stays visible.

The default mode is warn. In warn mode, the hook logs the hit and lets the
edit through. It gives no permission decision. An explicit allow suppresses
the user's own permission prompt on exactly those edits. Set
`test_guard_mode: "block"` in `config.json`, or in a repo's
`.loop-config.json`, to deny the edit instead. Set block mode only after the
log shows that the heuristic is accurate for your repo. `test_guard_subagent_only`
limits the hook to edits made by subagents.

This hook is a backstop for the workflow. The real defense against a hidden
divergence is still an independent, adversarial gate on the exact artifact.

## This is not a hard boundary

Read this section before you rely on the plugin. The in-session hooks give
best-effort workflow support. They are not a security boundary.

- A local command hook fires only when Claude Code calls the Bash tool. A
  hook that times out, fails to start, or gets bypassed (another terminal,
  another tool, CI) gates nothing.
- The guard does not chase deliberate obfuscation. Examples are an
  interpreter wrapper such as `bash -c '...'`, a temporary git alias such as
  `git -c alias.x=push x`, and an unusual `push.default` value. This kind of
  arms race has no end. It is also the wrong threat model for one trusted
  operator, whose real risk is skipping a step under pressure.
- Gate independence is a procedural record, not a cryptographic proof. The
  state file records who reviewed the work, when, and on which commit. It
  cannot prove that the review took place.

The real wall for a protected branch is server-side branch protection on the
remote, for example required status checks and required reviewers. You can
also use a remote pre-receive hook instead. If you need a boundary that a
determined or external actor cannot cross, set it up on the remote. The
plugin makes the four failure patterns hard to trigger by accident or under
pressure. It does not make them impossible.

## Skills by phase

The conductor loads a skill on demand at each phase, so orchestration stays
lean.

| Skill | Active phase | What it does |
|---|---|---|
| `conducting-the-loop` | All phases | Carries the phase order and the judgment steps. Loaded at the start of the session. |
| `orchestrating-parallel-agents` | DEVELOP | Starts independent or parallel work at the same time, and hands it off safely. Its file `parallel-builds-with-worktrees.md` covers the setup for concurrent writers. |
| `verifying-changed-units` | VERIFY | Measures coverage and mutation score on the changed units. |
| `running-the-gate` | REVIEW, GATE, REMEDIATE | Runs dennis, then Codex, on the exact commit, and directs root-cause remediation for each finding. |
| `documenting-the-slice` | DOCUMENT | Closes out the roadmap and the shipped log. |

## Program board

A read-at-a-glance kanban of where work stands: **Recently completed ·
Current · Next up**, with a per-card phase strip and a side-discussions list
under Current. It renders from one JSON document (`.loop-board.json`) that the
conductor owns and edits; `loop_board.py render` turns that JSON into a
self-contained HTML page. Kanban is the established board pattern (Trello,
GitHub Projects): three columns read left to right as done / doing / next.

The board stays current with no model tokens. Viewing it is a static HTML file,
never in the model's context. The `board_update` hook (PostToolUse on Bash, and
Stop) re-seeds and re-renders after each step, reacting to the signals the loop
already produces: the conductor's own `loop_state.py` and git calls are the
phase boundaries, and Stop marks the end of a step. The hook is a no-op in a
repo with no `.loop-board.json`, so it is inert until you create a board.

```bash
python hooks/loop_board.py --repo <project> init --title "My Program Board"
python hooks/loop_board.py --repo <project> refresh      # seed from roadmap + shipped log
python hooks/loop_board.py --repo <project> render --out board.html
python hooks/loop_board.py --repo <project> serve        # live local server (reads board.json)
```

`refresh` re-derives the derived columns from the current source each time, so
a card the source no longer produces is pruned rather than left beside the new
cards. It regenerates `recently_completed` from the shipped log (pure history;
entries marked `"pinned": true` survive), rebuilds `next_up` from the
not-yet-done roadmap items, and rebuilds `current` from the roadmap's
current-work table and live `.loop-state.json` phase. Authored cards survive
the rebuild: a hand-added card, a card moved with `move`, a phase pinned with
`set-phase` (carried by id while that id is still derived), and the questions
list are all kept. The derived/authored split uses each card's `source` field.
Small edit helpers avoid hand-writing JSON:

```bash
python hooks/loop_board.py --repo <project> add-question "1-sentence topic reminder"
python hooks/loop_board.py --repo <project> set-phase A-4 REVIEW   # pins the phase
python hooks/loop_board.py --repo <project> move A-4 recently_completed
```

`init` is non-destructive: it refuses to overwrite an existing board. Because
`refresh` now re-derives correctly, the old delete-and-reinit reset is no longer
needed; `init --force` is the explicit reset if you want a clean board.

A hook-driven refresh derives only the coarse phases it can prove from recorded
gates (PLAN -> DEVELOP -> REVIEW -> REMEDIATE -> GATE). The in-between phases
with no state trace (FRAME, SELF-CHECK, VERIFY, DOCUMENT), substep notes, and
side questions stay optional one-line conductor edits; a phase set with
`set-phase` is pinned, so the hook's refresh never overrides it.

Because the roadmap and shipped log live in another repo, point the board at
them (and name the repos to scan for live loop-state) in the `board` config
block below.

## Config

Plugin defaults live in `config.json`. A repo can override them with a
`.loop-config.json` file at its root.

| Key | Meaning |
|---|---|
| `protected_branches` | Branches that need a gate before an update. Default: `["main", "master"]`. |
| `roadmap_paths` / `shipped_log_paths` | Paths that the docs-current check requires the slice to touch. |
| `codex_required_risks` | Risk levels that require the Codex gate. Default: `["R2", "R3"]`. |
| `rules_gate_mode` | `block` (default), `warn` or `off` for the `rules_gate` hook. |
| `dev_rules_dir` | The canonical dev-rules checkout whose reads count for `rules_gate`. Default: `/home/cam/dev-rules`. |
| `rules_dirs` | Extra directories whose copies of the rulebooks count as read. |
| `escape_hatch` | When true, a command with a leading `DEVLOOP_OVERRIDE=<reason>` runs once. The plugin logs it to `.loop-audit.log`. |
| `board` | Program-board settings (see below). |

The `board` block (all paths resolve relative to the project root unless absolute):

| Key | Meaning |
|---|---|
| `roadmap` / `shipped_log` | Paths to the roadmap and shipped-log docs the `refresh` reads. |
| `repos` | Repo roots to scan for a live `.loop-state.json` (phase overlay). |
| `current_section` / `next_up_section` | Roadmap headings `refresh` reads current-work rows and next-up task bullets from. |
| `done_markers` | Tokens that mark a roadmap task done so `next_up` skips it. Default: `["DONE"]`. |
| `recently_completed_count` / `next_up_count` | How many cards to seed into each column. |
| `board_path` / `html_out` | Where the board JSON lives and where the hook renders the HTML. |

## Usage

The state file is set through `loop_state.py`. Do not edit
`.loop-state.json` by hand.

```bash
python hooks/loop_state.py init --slice <name> --risk R2 --rationale "<why>"
python hooks/loop_state.py record-gate dennis --status green --reviewer dennis --commit HEAD
python hooks/loop_state.py record-gate codex  --status green --reviewer codex  --commit HEAD
python hooks/loop_state.py check-merge --landing HEAD
```

The `init` command adds `.loop-state.json` to the target repo's
`.gitignore` file. The file is local to your machine.

## Install

```bash
claude plugin marketplace add <your-github-user>/dev-loop
claude plugin install dev-loop@cam-dev-loop
```

To try the plugin from a local checkout, run
`claude plugin marketplace add <path-to-a-local-clone>` instead.

## A note on compound commands

The guard checks one plain git command at a time. It denies a push or merge
that you combine with shell operators (`&&`, `;`, `|`, or command
substitution) or run through a wrapper, instead of parsing it. Run the
gated command on its own line.

For a push to a protected branch, run `git commit -m ...` on one line. Then
run `git push origin <branch>` on the next line. Do not combine them as
`git commit ... && git push ...`.

## Tests

```bash
uv run --python 3.11 --with pytest -- pytest -q
```

## Project loop: one orchestrator, slice runners

The `dev-loop` skill runs a project with many slices in flight. This is the standard
procedure:

- One live Claude Code session is the orchestrator. A `/loop` heartbeat fires about once an
  hour. Slice-runner hand-backs, background shells and Monitors wake it in between.
- A slice runner is a Sonnet subagent, started in the background, in its own worktree. It
  owns one slice from build to merge-ready: build, T0 per edit, merge the base branch, Codex
  self-review with the project's `codex-review` command (up to 3 rounds, fixed in the same
  session), the near test selection, push. The SHA it hands back carries both the Codex GO
  and the green near tests. A fix round after the
  orchestrator's review goes back to a runner the same way.
- The orchestrator reads each diff, runs Dennis on R2 code, dispatches the project's CI
  gate, runs the full suite when a testing trigger applies, merges and posts to Slack.
- Merge standard: review GO on the exact head (R2 also Dennis), CI green, the branch
  contains the base branch, near tests green on the head. Then
  `gh pr merge N --squash --match-head-commit HEAD_SHA`, run by itself. Run `gh pr ready N`
  first on a draft PR.

The full procedure is `skills/dev-loop/ORCHESTRATOR.md`. `skills/dev-loop/PLAYBOOK.md`
holds the done state per phase, the scenarios and the testing shapes.

Threat model: local, single user. The guards prevent accidents, not attacks.

### Setup

```bash
bin/devloop-install ~/bin
# then ask Claude: "start the dev loop"
```

Project settings live in `~/.local/state/devloop/PROJECT/project.json`. Set
`"mode": "live"` (the example config does). Nothing private is stored in the plugin.

### State and dashboard

`devloop-state` records every move: slice phases, heads, PRs, owner questions, problems,
lessons. `devloop-dash PROJECT --detach` serves the dashboard from those files, and
`devloop-tick PROJECT` refreshes `STATUS.md`. In live mode the tick starts no model
session and posts nothing. A slice move skips the headless evidence checks, but owner holds
still apply. The dashboard's merge counts come from the record `devloop-merge` writes, so a
`gh pr merge` does not add to them.

### Invariants

`devloop-state PROJECT invariants [--json] [--no-github]` checks the state against rules
that must always hold. It prints `FAIL <name> <subject>` for each break and `UNCHECKED
<name>` when a check could not get its data (`gh` down, a failed `git fetch`, a missing
questions page). It exits 3 when any check fails. The tick runs the same checks in every
mode and keeps each failure as an open problem `inv:<name>:<subject>`. STATUS.md ends with
an "Invariants" section. The checks only read: they change no slice, run or question.
An `illegal-move` problem comes from a past event, so it stays open until you close it
with `devloop-state PROJECT problem-close inv:illegal-move:<slice>`.

### Slice runners

Every runner brief is the runner header plus the task. The header ships as
`skills/dev-loop/runner-header.md`. Copy it to the project's config folder and replace each
`<...>` value:

| Value | Meaning | Decoy setting |
|---|---|---|
| `<RULES_DIR>` | the dev-rules folder | `/home/cam/dev-rules` |
| `<RECURRING_DEFECTS>` | the recurring-defects catalog | `/home/cam/dev-rules/catalogs/recurring-defects.md` |
| `<BUILDER_BRIEF>` | the project's builder brief | `/home/cam/obsidian-vault/10_Projects/decoy/handoffs/LOCAL-BUILDER-BRIEF.md` |
| `<NODE_DIRECTORY>` | where the test nodes are listed | `/home/cam/obsidian-vault/10_Projects/decoy/NODE-DIRECTORY.md` |
| `<TEST_RUNNER>` | how tests reach a node | `~/bin/vm-run <engine or cli> <worktree> '<command>'` |
| `<NEAR_TESTS>` | the near test selection; takes the worktree, the head SHA and a label | `~/bin/decoy-test t1` |
| `<CODEX_REVIEW>` | the Codex review command | `CODEX_PROFILE=review-low ~/bin/codex-review` |
| `<RELEASE_BAR>` | what a finding must meet to block | `~/.codex/v1-bar-preamble.md` |
| `<BASE>` | the base branch | `main` |
| `<COMMIT_SIGNOFF>` | the final line of each commit | `cam` |

Decoy keeps its filled copy at `~/.config/decoy/runner-header.md` and builds a brief with
`HEADER=runner ~/bin/devloop-build-brief KEY TASKFILE`.

### Hooks that touch this procedure

- `headless_merge_guard` denies a subagent any `gh pr merge` and any base-branch push. It
  does not restrict the top-level session unless `DEVLOOP_HEADLESS=1` is set.
- `pr_gate` denies opening a PR until `devloop-gate-pass` recorded the exact HEAD. The
  receipt says the review roster for the slice's risk passed on this head (R1 Codex, R2
  Dennis then Codex) and the docs are synced. The orchestrator records
  it only when both are true, and runners never record it. Run the PR command by itself,
  with `--title` and `--body-file`.
- The `pre-push` shim refuses a loop worker's base-branch push, a tag move and a force push
  over unknown commits. A runner's feature-branch push passes.
- `gate_guard` (registered by this plugin's `hooks/hooks.json`) denies every `gh pr merge`
  in a git repo. If an installed guard denies the merge, the session stops and asks the
  owner.

### Headless mode (optional, off)

The plugin also has a cron-driven loop. `devloop-tick` starts a fresh model session per
tick with `skills/dev-loop/TICK.md` as its prompt. `devloop-dispatch` runs each step (build,
test, review, each fix) as its own detached run, and `devloop-merge` merges only after its
evidence checks: an applied builder run wrote the head, the approved plan is unchanged, and
the branch is current with its base. `devloop-cron add PROJECT` installs the schedule. Set
`"mode": "headless"` to use it. It is not the default: one run per step cut merges from 20
to 40 a day to 8 or 9.

Tests: `pytest tests/devloop`.

### Follow-ups

- Group the 23 modules under `devloop/` into subpackages (run lifecycle, slice state),
  keeping the CLI and the public imports.
- Record a `gh pr merge` in the merge ledger, so live-mode merges show in the dashboard
  counts.
