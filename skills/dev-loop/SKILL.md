---
name: dev-loop
description: Run the dev loop for a project from one live orchestrator session, with runners as subagents. Use when the user says "dev loop", "start the dev loop", "check the dev loop", "stop the dev loop", or names a roadmap row to build. Covers the five steps (align, slice, build, prove, ship), how to merge, and where the state lives.
---

# Dev loop

One live Claude Code session is the orchestrator. It plans rows, starts runners, runs
reviews, merges and talks to the owner. A runner is a subagent that builds one ticket in
its own worktree.

The loop keeps no state of its own. GitHub holds it: see "Where the state lives".

## What stays private

A code repo can be public. The working conversation is not: tickets, owner questions,
deferred findings and review verdicts. They live in the tracker repo, the private repo
the project config names as `tracker`. In a code repo, write only what a stranger may
read:

- A pull request's title and body say what changed and why. No findings, no owner
  decisions, no link text copied from a ticket; the ticket's number in the tracker is
  enough.
- A receipt's note is a bare result: "GO", "NO-GO", "near tests green, 212 selected".
- A finding about a weakness (a leak, a bypass, a missing check) is never written in a
  code repo, whether it blocks or is deferred.

A hook refuses `gh issue create` anywhere but the tracker.

## Words

| Word | Meaning |
|---|---|
| Row | One roadmap row: a feature or a fix the owner asked for |
| Plan | The row's plan file in the repo's `docs/plans/` |
| Ticket | An issue in the tracker repo: one thin, complete piece of the row |
| Tracker | The private repo that holds tickets, owner questions and follow-ups |
| Runner | A subagent that builds one ticket and hands it back |
| Row branch | `row/ROW`, where a low-risk row's tickets collect before the gate |
| Gate unit | A pull request into the base branch. The full gate runs once per gate unit |
| Receipt | A commit status `loop/NAME` on one exact commit (`loop-receipt`) |

## The five steps

```text
ALIGN -> SLICE -> BUILD -> PROVE -> SHIP          LEARN after each row
```

Risk sets the depth of each step. Classify it first, by the project's risk rulebook
(R0 to R3), from the highest-risk thing the row touches. Risk only rises.

| | R0 | R1 | R2 | R3 |
|---|---|---|---|---|
| Plan | a paragraph in the ticket | one page | full plan | full plan |
| Plan review | none | one reviewer, one round | both reviewers, same commit | both, plus the owner |
| Gate unit | the row | the row | each ticket | each ticket |
| Receipts to merge | tests | tests, one review | tests, both reviews | R2 plus `owner` |

The receipts row is the default. The project config can change it (`gates`).

### 1. ALIGN: agree what the row is

Do this once per row. Read the roadmap row, the code at the fresh base branch, and the
rulebooks the routing table selects.

- Write the plan to the standard of the development-loop rulebook's PLAN section. It
  pins the guarantee and the non-goals, the expected size, and the seams the tests go at.
- Settle open decisions before building. With the owner present, they run
  `/grill-with-docs`, which also keeps `GLOSSARY.md` and the decision records current.
  Without the owner, put every open decision in one `needs-owner` issue: numbered, each
  with your recommended answer, worded so "yes" accepts it. Take the recommended answer
  on a technical question and say so. Wait only for product, spend and R3 decisions.
- Send the plan for review at the depth in the table. Both reviewers read the same plan
  commit at the same time. Two rounds at most, then the owner decides.
- R0 and R1: the plan is the first commit on `row/ROW`, and the reviewer's verdict is a
  comment on the row's first ticket. R2 and R3: the plan lands first as its own
  small pull request with the row's risk label, so every ticket branches from a base
  that has it. The review receipts on that pull request are the plan review.

### 2. SLICE: cut tickets

Cut the plan into tickets by the rules of the `to-tickets` skill:

- Each ticket is a thin path through every layer it needs, and can be checked alone.
- Each ticket fits one fresh context window.
- Each ticket names the tickets that block it. Refactoring that makes the change easy
  comes first. A wide mechanical change goes expand, migrate in batches, contract.
- For low-risk work, fold a preparation ticket into the first behavior ticket and the
  docs into the last one. Every ticket pays a fixed cost.

File each ticket as an issue in the tracker, with the labels `risk:Rn` and
`ready-for-agent`. The title starts with the repo it changes (`engine: ...`). The body
carries: what to build, the acceptance criteria, "Blocked
by", the plan section, the playbook (`playbooks.md`) and the test scope. A row that spans
repos is ordered by `repo_order` in the project config, lowest layer first.

### 3. BUILD: runners on the frontier

The frontier is every open ticket whose blockers are closed. Start one runner for each,
up to `capacity.runners`, each in the background and in its own worktree. Never start two
runners on the same files.

A runner's brief is `runner-brief.md` plus the ticket. Send pointers, not copies: the
ticket number, the plan path and section, the playbook name. Give it a branch named
`t/ROW-ISSUE-words`, based on `row/ROW` for R0 and R1 and on the base branch for R2 and
R3.

When a runner hands back:

- R0 or R1 ticket: check the hand-back's spec list and the diff size against the plan.
  Merge the ticket branch into `row/ROW` (`git merge --no-ff`), push, and close the
  issue with the head in a comment. Start whatever that unblocks.
- R2 or R3 ticket: its branch is the gate unit. Go to PROVE.
- BLOCKED or FAILED: read the reason. Retry once with the reason in the brief. A second
  failure on the same ticket goes to the owner as a `needs-owner` issue.

Open the gate unit's pull request as a draft as soon as its branch has a commit, with the
`risk:Rn` label. CI then runs on every push, while the work goes on.

### 4. PROVE: the gate, once per gate unit

Run the gate when the unit is complete: every ticket of the row is in `row/ROW`, or the
R2 ticket came back. A long row is gated in batches of about `batch_lines` changed lines.

Start everything at once on the exact head. Nothing here waits for anything else:

- the reviewers the risk needs, each with `review-brief.md`. An R2 runner already ran
  the cross-model review on the head it handed back: read its verdict file and record
  that receipt, and start only the second reviewer;
- the tests, when the runner's `tests` receipt is not on this head, and the full suite
  when a trigger from the testing rulebook applies;
- `/code-review` on the diff, as a pre-check. It adds no receipt.

Record each verdict on the head it read:

```bash
loop-receipt set review-codex --sha HEAD_SHA --state success --note "GO, 0 blocking"
```

A GO-WITH-FIXES is a failure. Triage every finding before any fix:

- It blocks when it is inside the plan's guarantee, meets the release bar, and shows how
  the failure happens in real use: a failing test, a command and its output, or the exact
  call path.
- Anything else becomes a `loop:follow-up` issue in the tracker. It is not sent to a
  fixer.

Send all blocking findings, from every reviewer, to one fix runner in one brief. It fixes
each at the root with a test that fails before the fix. The new head has no receipts, so
each required reviewer reads the delta (old head to new head, plus the open findings) and
the tests run again.

Fix rounds: a runner fixes rounds 1 and 2, the cross-model fixer fixes round 3, then the
row stops and goes back to ALIGN with a `needs-owner` issue. Do not start a fourth round.

### 5. SHIP: merge and close

Merge when all of these hold on the pull request's head:

- the receipts for its risk are green (`loop-receipt check --pr N`);
- CI is green;
- the branch contains the base branch;
- the docs are in the diff: changelog, the shipped-log entry naming this pull request,
  the roadmap row moved off, the plan's status line.

If the base moved, merge it into the branch. Then run
`loop-receipt carry --from OLD_SHA`. Reviews carry when the base touched none of the
unit's files. Tests carry only when the base brought in docs alone; otherwise run them
again. Any other new commit needs every receipt again.

Then, each as a command by itself:

```bash
gh pr ready N
```

```bash
gh pr merge N --squash --match-head-commit HEAD_SHA
```

The guard hook reads the receipts and refuses the merge when one is missing. A refused
merge is a stop: read the reason and fix that, never work around it. For R3, record
`loop-receipt set owner` only after the owner says go in this session, for this head.

After the merge, in the background: the plain-language note to the owner, the graph
refresh when the project keeps one, the worktrees and branches removed once nothing in
them is unpushed, and the row's issues closed.

## LEARN

When a row closes, look at what the reviewers found and what came back for a fix.

- A defect class seen twice gets a mechanical check, by the order in the `correct` skill:
  remove it by design, then a type, then a lint or guard test that names the fix, then a
  behavior test. A written rule comes last and only for a judgment call. File it as a
  ticket.
- When the check lands, delete the written rule it replaces.
- Once a week, report to the owner from GitHub: lead time per pull request (opened to
  merged), fix rounds (failed review receipts per pull request), and which reviewer found
  the blocking findings. A gate or rule that caught nothing is the owner's to cut.

## Each wake

Events drive the loop: a runner's hand-back, a finished review or test run, a CI result.
Keep a `/loop` heartbeat about 60 minutes out as the fallback, never as the pacing.

1. Hand-backs: merge into the row branch, or start the gate.
2. Verdicts: record receipts, triage, start the fix runner.
3. Merges: every gate unit whose receipts and CI are green.
4. Frontier: start runners up to capacity. Gates and merges go before new work.
5. Owner: answer or file `needs-owner` issues. Say which defaults you took.
6. Signals: the base branch red means stop merging and fix it first. A ticket in flight
   over two hours with no runner means act on it now.

## Where the state lives

| Fact | Where | Read it with |
|---|---|---|
| What is planned | the roadmap, and the plan file | the files |
| Tickets and their order | tracker issues, `ready-for-agent`, "Blocked by" | `gh issue list -R TRACKER --label ready-for-agent` |
| Risk | the `risk:Rn` label | the ticket, and its pull request |
| In flight | open pull requests and ticket branches | `gh pr list` |
| Reviews and tests | receipts on the head | `loop-receipt show --sha SHA` |
| Ready to merge | receipts plus CI | `loop-receipt check --pr N` |
| Owner questions | `needs-owner` issues in the tracker | `gh issue list -R TRACKER --label needs-owner` |
| Deferred findings | `loop:follow-up` issues in the tracker | `gh issue list -R TRACKER --label loop:follow-up` |
| What shipped | merged pull requests, and the shipped log | `gh pr list --state merged` |

For "status", answer in plain language from those: what shipped, what is in flight per
row, what waits on the owner, what is stuck and why.

## Start and stop

Start: check `setup.md` is done for the project, read the roadmap and the open issues and
pull requests, then run "Each wake" and set the heartbeat.

Stop: end the heartbeat and let running runners finish. Their branches and the receipts
on them are the hand-over; nothing else needs saving.

## Stop and ask

Ask the owner only for product decisions, new spend, and any R3 action. Everything else
proceeds on the recommended default, stated afterwards.

## Files in this folder

- `runner-brief.md`: the header of every runner brief.
- `review-brief.md`: the brief for every reviewer.
- `playbooks.md`: one short recipe per kind of work.
- `setup.md`: one-time setup, the outside skills the loop uses, and the move from the old loop.
- `project.example.json`: the project config.
