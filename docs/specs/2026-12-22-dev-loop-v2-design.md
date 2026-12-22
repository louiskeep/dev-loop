---
Status: record
updated: 2026-12-22
---

# Dev loop v2: design and comparison

This records why the loop was rewritten on 2026-12-22, what changed against the loop it
replaces, which owner rules it changes, and what is not yet proven. The procedure itself
is `skills/dev-loop/SKILL.md`; this page does not restate it.

## Why

The old loop gave good results and had two costs the owner named: it was slow, and it was
built in-house. It had grown in three layers that all stayed live:

1. a single-slice conductor (`conducting-the-loop`, `.loop-state.json`, `gate_guard`);
2. a project loop on top (`devloop-state`, slice runners, the dashboard, `pr_gate`, a
   `pre-push` shim), with its own second set of receipts;
3. a headless cron mode, switched off because it cut merges from 20 to 40 a day to 8 or 9.

Two decisions by the owner shaped the rewrite (2026-12-22):

- GitHub is the state. Tickets are issues, slices are pull requests, risk is a label,
  and review and test results are commit statuses on the exact head.
- The issues live in one private tracker repo. Two of the code repos are public, and
  tickets, owner questions and deferred findings must not be readable there.
- Low-risk rows (R0, R1) are gated once per row on an integration branch. R2 and R3
  tickets are still gated one by one.

## Size

Lines, counted with `wc -l` on `main` before and on this branch after.

| | Before | After |
|---|---|---|
| Code (hooks, `devloop/`, `bin/`, dashboard web files) | 18,391 | 1,007 |
| Tests | 21,167 | 988 |
| Skills, agents | 1,579 | 639 |
| README | 695 | 75 |
| Bundled copy of the rulebooks | 2,610 | 0 |
| Hooks registered | 9 commands on 4 events | 3 commands on 2 events |
| Commands on `PATH` | 9 (`devloop-*`) | 1 (`loop-receipt`) |

## Step by step

| | Old loop | New loop |
|---|---|---|
| Phases | FRAME, PLAN, DEVELOP, SELF-CHECK, VERIFY, REVIEW, REMEDIATE, GATE, DOCUMENT; plus DONE, PARKED, HELD as recorded states | ALIGN, SLICE, BUILD, PROVE, SHIP; LEARN after a row |
| Kinds of work | One spine for everything | A playbook per kind (feature, bugfix, refactor, performance, contract, ui, docs, hillclimb), each naming its rulebooks |
| Rules a runner reads | The routing table, the universal, development-loop and testing rulebooks, the local-operations profile, the builder brief and the defects catalog, before the first edit; a hook denied the edit otherwise | The universal rulebook, the rulebooks its playbook names, the defects catalog and the builder brief. No hook checks the reads |
| Plan | Per row, with one or two review rounds per reviewer in sequence | Same content. Reviewers read the same plan commit at the same time. Open decisions go to the owner in one batch |
| Slicing | A slices table in the plan | Tickets as issues with blocking edges; runners start on the whole unblocked frontier |
| Gate unit | Every slice | R0 and R1: the row, in batches of about 800 changed lines. R2 and R3: the ticket |
| Review order | Dennis, then Codex, one after the other | Same head, same time |
| CI | Started when the pull request opened, which a hook allowed only after the reviews passed | The draft pull request opens at the first commit, so CI runs during the build and the reviews |
| What blocks | A finding that meets the release bar and the plan's guarantee | The same, and the reviewer must show how the failure happens: a failing test, a command and its output, or the call path |
| Fix rounds | 1 to 3 by a Claude runner, 4 to 6 by Codex, then redesign | 1 and 2 by a runner, 3 by the cross-model fixer, then back to the owner |
| Receipts | Two local files (`.loop-state.json`, a `-quality-gate` file in the git dir) and the state store's evidence records | Commit statuses `loop/NAME` on the head |
| Stale review after a fix | Detected by comparing the recorded head | True by construction: a new commit has no statuses |
| Base branch moved | Evidence carried by `carry.py` rules inside the state store | The same rules (`carry.py` kept), applied by `loop-receipt carry` |
| Merge | `gh pr merge --match-head-commit`, checked by two hooks and, in headless mode, `devloop-merge` | The same command, checked by one hook that reads the statuses |
| Bookkeeping | About a dozen `devloop-state` commands per slice, a tick log, a dashboard sync each tick | None. GitHub already has it |
| Docs | A DOCUMENT phase after the merge, with a docs agent | In the pull request, read by the reviewers. Only the owner note and the graph refresh come after the merge |
| Owner questions | Dashboard "Needs you" and `devloop-state ask` | Issues labelled `needs-owner`, in the private tracker |
| Status | Dashboard, `STATUS.md`, invariants checker | `gh` queries listed in the skill |
| Learning | Lessons and problems recorded in the state store; a defects catalog every runner reads | A defect class seen twice becomes a mechanical check, and the written rule is deleted |

## Where the time goes

No timings were measured for this rewrite. The counts below come from reading the two
procedures, for a low-risk row cut into four tickets with no fix rounds.

| Step | Old | New |
|---|---|---|
| First cross-model reviews | 4 | 1 |
| CI gates before a merge | 4 | 1 |
| Merges to the base branch, each with its close-out | 4 | 1 |
| Owner notes | 8 (before and after each merge) | 1 |
| State commands | about 40 | 0 |
| Things that wait on a review before starting | CI, the pull request | nothing |

The old runner header said a review that sends work back costs about an hour. The proof
rule, the single fix brief and the three-round stop aim at that cost; whether they cut it
is the first thing to measure (see "Not proven").

The price: a row's review reads one larger diff, a defect in the first ticket is found
at the row gate instead of at that ticket, and the base branch gets fewer, larger merges.

## What comes from outside

| Source | What the loop uses | How |
|---|---|---|
| mattpocock/skills | Alignment by grilling with a glossary and decision records; tracer-bullet tickets with blocking edges and a frontier; test-first at agreed seams; the bug diagnosis loop | The plugin's skills, named at each step |
| cursor/plugins, pstack | Routing by kind of work; "a finding survives only when a run proves it"; fix a repeated mistake at the highest level that enforces it, docs last; a generated verify skill per repo | The playbooks and the review brief follow these patterns and name the skills; `correct` and `create-verification-skill` are used as they are |
| garrytan/gstack | Browser QA for UI work; a pull request that carries its own evidence; delete a gate or skill that does not earn its place | `qa` is optional for the ui playbook; the receipts are the evidence; the weekly report in LEARN |
| karpathy/autoresearch | One editable surface, a fixed budget, one metric, keep or discard | The hillclimb playbook |
| GitHub | Commit statuses, labels, issues, required status checks | The state store |

None of the four is installed whole. Each row of `setup.md`'s table says what the loop
does when that plugin is absent.

## Owner rules this changes

Each of these replaces a dated owner rule or a deliberate behavior of the old loop. The
dev-rules branch of the same date carries the matching rulebook edits.

1. **Review order.** The local-operations profile put the cross-model gate after the
   independent review. Both now read the same head at the same time. Both receipts must
   still be green on the exact merge head, so the final artifact is still read by both.
2. **Gate unit.** R0 and R1 work is gated per row, not per slice (owner, 2026-12-22).
3. **Shipped log.** The entry was added after the merge with the merge SHA. It is now in
   the pull request and names the pull request, so no second docs change follows a merge.
4. **Fix rounds.** Six rounds before a redesign become three before the owner decides.
   This matches the development-loop rulebook's own three-round rule.
5. **Reading the rules.** `rules_gate` denied a first edit until the session had opened
   four rulebooks, and checked each plan for a "Rules consulted" line. The hook is gone.
   The plan still carries the line and the plan reviewer still checks it.
6. **Pull request before review.** `pr_gate` and the repos' own push gates refused a
   pull request, or any push, until the reviews had passed. The draft pull request now
   opens first.
7. **The orchestrator's diff read.** The orchestrator read every slice's diff. For R0 and
   R1 tickets it now checks the hand-back and the size; the reviewers read the row diff.
8. **Docs agent.** Barry is removed. The runner writes the docs in the same branch.
9. **"Done" claims.** `done_claim_check` warned when a session said "done" without a
   gate. Removed; the merge hook is the check.
10. **Dashboard.** The dashboard, `STATUS.md`, the program board and the invariants
    checker are removed with the state store they read.
11. **Headless mode.** Removed. It was off.

Unchanged: the risk levels and what each requires, the exact-head rule, the release bar
and the plan's pinned guarantee, the test tiers and full-suite triggers, the choke-point
and placement rules, proportionality, the cross-model reviewer and its usage tiers,
holding a merge when the cross-model reviewer is out of quota, and `test_guard`.

## What the hook does and does not do

`loop_guard` refuses a push to a base branch, any merge by a subagent, a review receipt
set by a subagent, and an orchestrator merge without green receipts on the named head.
It is for one trusted operator and their agents. It does not chase obfuscated commands.

GitHub cannot require different statuses for different labels, so the server can require
`loop/tests` and CI on every pull request but not the review receipts per risk. Those are
enforced only by the hook. A receipt is also only a record: it says a review was reported
on that commit, not that the review was good.

## What is public

The old loop kept tickets, questions and findings in local files. With GitHub as the
state they would have been public on the public code repos, so they go to the private
tracker (`tracker` in the project config), and a hook refuses an issue filed anywhere
else. What a public code repo still shows: branch names, pull request titles and bodies,
the risk label, and receipt names with a bare result. The procedure limits each of those
to what a stranger may read, but only the issue rule is enforced by code. Plan files in
`docs/plans/` were already public and are unchanged.

## Not proven

- The loop has not run a row end to end. The Python is tested (115 tests, and a mutation
  check of each merge rule). Reading a pull request and its statuses was tried against
  the real GitHub API; the rest of the hook's GitHub calls ran against a fake.
- Writing a commit status needs a token that may do so. That was not tried against the
  real repos.
- The plugin install commands and skill names were read from the four repositories on
  2026-12-22 and not run. pstack is written for Cursor; its skills were read, not run in
  Claude Code.
- The speed-up is argued from step counts, not measured. Measure lead time and fix
  rounds on the first three rows and compare with the old merge counts.
- Row-level gating has not been tried on a row with a defect in an early ticket.

## Follow-ups

- Remove the repos' own push gates (`setup.md`, step 6.5) before the first row.
- Add `GLOSSARY.md` to each repo during its first ALIGN.
- After three rows: decide whether `batch_lines` is right, and whether the server should
  also require `loop/review-codex`.
