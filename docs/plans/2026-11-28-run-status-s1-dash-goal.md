---
Status: plan
updated: 2026-11-28 (revision 3, after Codex round 2)
---

# RUN-STATUS S1 and DASH-GOAL: build plan

Rules consulted: README, 00-universal, risk-and-exceptions, development-loop,
profiles/local-operations, feature-dev, bugfix, testing, proportionality,
cross-cutting-concerns, architecture, api-and-compatibility, observability-and-resilience,
workspace-and-vcs.

This plan covers two small slices of the dev-loop plugin (`/home/cam/dev-loop-plugin`).
They touch different files, so they can be built at the same time in two worktrees and
merged in either order.

| Slice | Risk | What | Design source |
|---|---|---|---|
| `RUN-STATUS--S1` | R1 | Read-only invariants that report stale or wrong rows each tick | `docs/plans/2026-11-27-run-status-db.md` sections 3, 7 and 10.3 S1 |
| `RUN-STATUS--DASH-GOAL` | R1 | Fix five bugs Codex found in the dashboard goal reader and top bar during S0c | `s0c` PR body, "Known issues" list |

Both slices branch from the plugin's `origin/main` (`dc1e0b3`, the S0c merge, which is
also the installed source: `~/.local/share/devloop/lib/SOURCE`). Do not branch from
`.worktrees/dash-mc`: it is at `37377dc`, one commit past main, and that commit is not
part of either slice.

Review: Codex code review for each slice (R1). V1 bar: a broken function or wrong data.
Edge cases outside the guarantee of each slice go to the V2 log at the end.

## Code facts this plan relies on (origin/main `dc1e0b3`)

- `devloop/` has 27 top-level modules and no `devloop/state/` package yet. No
  `docs/CODEMAP.md`.
- `tick._pass` (tick.py:195) runs `runs.collect`, `notes.reconcile_hold_questions` and
  `slices.drain_pending_board`, then returns early for PAUSE, live mode and cap. It reads
  `tick-state.json` at the start and writes it again after the model call.
- Problems: `notes.problem(project, key, impact=, fix=, detail=)` upserts into
  `problems.json` and counts sightings; `notes.problem_close` raises `NotesError` for an
  unknown key. Keys must match `store.TOKEN` (colons and dots are allowed).
- `status.render_status` (status.py:110) builds STATUS.md; "Known problems" lists open
  problems.
- `state_cli.py` is 298 lines; subcommands are added in its `add_subparsers` block.
- `merge.repo_settings(cfg, repo)` gives the repo config (with `slug`), the merge rules
  (`required_checks`, `gate_status`) and the base branch.
- Slice fields: `repo`, `pr`, `branch`, `head`, `phase`, `waiting_on`, `next_action`,
  `run`, `park_reason`, `hold_question`, `last_moved_at`, `evidence`. There is no merge
  time field. The merge ledger `merges.json` (`board.record_merge`, board.py:182) holds one record per repo, PR and head, with the slice key and its first-recorded time.
- `shipped_doc` in `project.json` is an absolute path inside the CLI repo
  (`/home/cam/vscode/decoy/docs/RECENTLY-SHIPPED.md`). Entries name PRs as
  `engine #806` or `CLI #415`.
- The goal reader is `devloop/dash/roadmap.py: goal` and `count_section`. The view puts
  its result into `kpi` at view.py:1284. The top bar renders it in
  `render_live.top_bar`. The controls block is `render_control.controls`.

# Slice 1: RUN-STATUS--S1, read-only invariants (R1)

## Guarantee and non-goals

**Guarantee.** Each tick, in every mode, runs the S1 invariants over the current JSON
state and GitHub. A failure is printed as `FAIL <name> <subject>`, is kept as an open
problem `inv:<name>:<subject>`, and is listed in STATUS.md. A check that cannot get its
data reports `unchecked`, never pass. A check that raises does not stop the others. No
invariant writes to a slice, a run or a question.

**Non-goals.** No change to the write path (`slices._move` and its live bypass stay as
they are; that is S2). No run rows, leases or I3, I8, I9, I13 (S3b). No I17 (S5). No
automatic fixes. No Slack alert in live mode (design 10.4, output surfaces). No new
dashboard panel: open `inv:` problems already show in the dashboard problems list.

## Behavior

1. **Package.** New `devloop/state/` with `__init__.py`, `phases.py`, `invariants.py`
   and `probes.py`. Import rule from design 3.2: `phases.py` and `invariants.py` import
   nothing from `devloop` except `devloop.scrub` and each other. `probes.py` imports
   only `devloop.store`, `devloop.project`, `devloop.scrub` and `devloop.state`. Nothing
   in `devloop.state` imports `slices`, `runs`, `notes`, `merge`, `board`, `tick` or
   `state_cli`. The one integration point is a new function in the existing top-level
   `devloop/check.py`, `run_invariants(project, *, github=True)`. It builds a typed
   `Sources` object from the existing owners (`slices.list_slices`,
   `slices.TRANSITIONS`, `slices.ACTIVE`, `slices.OWNER_PARKS`, `notes.load_questions`,
   `notes._lifts_hold`, `notes.problem`, `notes.problem_close`, `board.merge_records`,
   `merge.repo_settings`) and passes it to `devloop.state`. The tick hook and the
   `invariants` command both call `check.run_invariants`, so no rule is copied.
2. **`state/phases.py` (pure).** `kind_for_key(key) -> "plan" | "build"` (plan when
   the slice id is `plan` or ends in `-plan`, as in `RUN-STREAM--plan` and
   `58--G7-2-plan`). `PLAN_BAD_PHASES` (DEVELOP, SELF_CHECK, VERIFY, GATE, DOCUMENT).
   `live_moves(headless, kind)`: the headless table passed in, plus the live moves
   listed in design 10.3 S2, minus the plan-kind refusals and DOCUMENT to DOCUMENT. The
   headless table is an argument so `phases.py` does not import `slices.py`. S2 moves
   `PHASES` and `TRANSITIONS` into this module and drops the argument.
3. **`state/invariants.py` (pure).** `INVARIANTS`: one entry per check with name,
   check function over a `Snapshot`, the probe names it needs, and a fixed impact and
   fix text for the problem record. Each check returns a list of results
   `(subject, "fail" | "unchecked")`; no result means pass. `Snapshot` is a typed
   object: cfg, mode, now, slices, events since the stored offset, questions (or None
   when the page is missing), headless run directory names with their marker files,
   and probe results (git facts per repo and PR facts per repo and number, each value
   or `UNCHECKED`).
4. **The S1 checks** (definitions from design section 7; the details below are the
   choices this plan makes where the design leaves one open):
   - I1 `plan-in-build-phase`: `kind_for_key` is plan and phase in `PLAN_BAD_PHASES`.
   - I2 `document-without-shipped-entry`: DOCUMENT or DONE, `pr` set, merge time older
     than 2 h, and no line in the shipped doc at the CLI repo's `origin/main` matches
     `<label> #<pr>` (case-insensitive, word bounded; label is the repo name, so
     `engine #817`, `cli #415`). Merge evidence comes from the merge ledger
     (`board.merge_records`, `merges.json`, keyed by repo, PR and head, written once by
     `board.record_merge`) and the GitHub PR facts from I6. The merge age is decided
     in this order: GitHub `merged` true with `mergedAt` gives the merge time; else a
     ledger record with the slice key and the slice `pr` whose `at` is older than 2 h
     proves the merge is at least that old (the ledger `at` is the local recording time,
     never earlier than the merge); else, with a newer ledger record, no record, or an
     open PR, I2 reports `unchecked` for that slice, never fail. Phase moves and
     `merged` events are not used. The shipped doc
     path is `shipped_doc` made relative to the repo that contains it. No `shipped_doc`
     in config: the check is not run (it reports nothing). A failed fetch or a missing
     file at the ref: `unchecked`.
   - I4 `waiting-on-answered-question`: the legacy free-text rule only (S1 has no
     `waiting_kind`): `waiting_on` or `next_action` contains "owner" or "question"
     (case-insensitive). Tokens are taken with the `store.TOKEN` grammar
     (`[A-Za-z0-9][A-Za-z0-9._:-]*`, trailing `.,;:)` stripped), so `ENGINE-PIN--0.28.5`
     and lowercase keys stay whole. A token equal to a stored question key decides on
     that question: fail when it is answered or defaulted. A token that is not a full
     key is a shorthand only when exactly one stored key starts with `<token>--`; it
     then decides on that one question. A shorthand that matches two or more keys
     decides nothing. Questions page missing or unreadable: `unchecked`.
   - I5 `gate-branch-lacks-main`: GATE, or REVIEW whose latest review evidence verdict
     is GO, with a `branch`: `git merge-base --is-ancestor origin/<base>
     origin/<branch>` is false. Fetch failed, or the branch ref is missing after a good
     fetch: `unchecked`.
   - I6 `pr-state-mismatch`, I7 `head-mismatch`, I14 `required-check-red`: from one
     GraphQL call per repo, as in design section 7 (aliases per PR number, `isRequired`
     per check with the PR number, pageInfo cursors, `mergeStateStatus`, fallback to
     one `gh pr view` per PR at most once per 10 minutes). I7 compares with the
     existing abbreviated-head rule from merge. Any missing data needed to decide:
     `unchecked`.
   - I10 `illegal-move`: each `slice-moved` event after the stored offset. Two rules.
     (a) Kind, in every mode: a plan slice moved into `PLAN_BAD_PHASES` fails (the
     headless table allows PLAN to DEVELOP, so this rule is applied on top of it).
     (b) Table: `from` to `to` not in the table for the mode (`slices.TRANSITIONS`
     headless, `live_moves` live) fails. S1 events carry no mode; S2 adds it. The mode
     used is the one stored with the offset by the previous scan. When that stored
     mode differs from the current mode, a move that is legal in one table and not the
     other reads `unchecked`; rule (a) still applies. The first run stores the end of
     `events.jsonl` and the current mode, and checks nothing. I10
     results are event facts, so an I10 problem is not closed by a later pass. The
     orchestrator closes it with `devloop-state <p> problem-close`.
   - I11 `held-without-question`: an owner hold is HELD, or PARKED with `park_reason`
     in `slices.OWNER_PARKS` (the same test `notes._effects` uses). For an owner hold
     the check fails when (1) `hold_question` is empty, or (2) the question named by
     `hold_question` is not on the page, or (3) that question's accepted answer lifts
     the hold (`notes._lifts_hold`) but the slice is still HELD, or still owner-PARKED
     with `owner_answered` false. An open question, or an answer that keeps the hold
     (`keep-held`), passes. Case (3) is an unapplied answer: answers are applied when
     saved or by `read_answers`, so it means that step failed.
   - I12 `stale-slice`: phase in `slices.ACTIVE`, `waiting_on` empty,
     `last_moved_at` older than 12 h, and no run activity for the slice in the last
     12 h. Run activity is the newest mtime of the files the wrapper itself watches
     (`out/log` in the run's out dir and the request's `out` file, as in `wrap.py:62`)
     and of the run's `exit` file. Directory mtimes are not used. Tests set file times
     with `os.utime`, so a copied fixture cannot look fresh.
   - I15 `orphaned-headless-run`: mode live, a run directory with `exit` and none of
     `applied`, `rejected`, `released`, `discarded`. Subject is the run id. A slice
     whose `run` names such a run also fails, with the slice key as subject.
   - I16 `pr-shared`: two or more slices not in DONE, PARKED or HELD with the same
     `repo` and `pr`. Subject `<repo>-<pr>`.
5. **`state/probes.py` (I/O).** `build_snapshot(project, *, github=True) -> Snapshot`.
   One `git fetch origin` per configured repo per tick, reused when younger than 5
   minutes. GraphQL through `gh api graphql`, cached by repo, PR and head for up to 10
   minutes. Stamps, the GitHub cache, the I10 event offset and its mode live in a new
   `invariants-state.json`, not in `tick-state.json`: `_pass`
   reads `tick-state.json` at its start and writes it back after the model call, which
   would overwrite a write made in between. With `github=False`, I6, I7 and I14 read
   `unchecked`.
6. **Runner.** `check.run_invariants` holds `store.locked(invariants-state.json)` for
   the whole scan: snapshot, checks, recording, then the state write. So a manual run
   and a tick never overlap, and an older scan cannot finish after a newer one.
   `invariants.run(snapshot)` runs every enabled check and returns, per check, either
   "error" or a result that carries two sets: fail subjects and unchecked subjects (a
   whole-check `unchecked`, such as `gh` down, is the unchecked marker for every
   subject). A check that raises gives
   "error": it prints `FAIL invariant-error <name>`, upserts
   `inv:invariant-error:<name>`, and leaves every open problem of that check as it is.
   Recording, in order: read the set of open `inv:` problems once at the start; upsert
   `inv:<name>:<subject>` for each fail; close an open problem of a non-error check
   only when its subject is in neither the fail set nor the unchecked set, and the
   check was not wholly unchecked (never for I10); leave the problems of "error"
   checks open; close `inv:invariant-error:<name>` once that check returns a result
   again. An I10 finding whose problem is already open is not upserted again, so a
   replayed event does not add a sighting. The headless first-sighting alert fires for
   a problem that was not open at the start of the scan (not on `count == 1`). Only
   after every problem write has returned does the scan write the new event offset,
   mode, stamps, cache and the unchecked names to `invariants-state.json`. If recording
   raises, or I10 returns "error", the old offset and its mode stay, and the next scan
   reads the same events again.
7. **Command.** `devloop-state <p> invariants [--json] [--no-github]`. Prints
   `FAIL <name> <subject>` and `UNCHECKED <name>` lines (subjects are keys, run ids and
   `repo-pr` only). `--json` prints the same results as a list. Exit 3 when any check
   fails, else 0. Added as one subparser in `state_cli.py` that calls into
   `devloop.state`.
8. **Tick hook.** In `tick._pass`, after `slices.drain_pending_board` and before the
   PAUSE check, so it runs in every mode: call `check.run_invariants` and print the
   lines to stdout. The existing `notes.reconcile_hold_questions` call before it reads
   the questions page and today ends the tick on a damaged page. `_pass` now catches
   `notes.NotesError`, `store.StoreError` (an unmatched page marker) and `OSError` from
   that call only, writes nothing to the page,
   and goes on; the invariant scan then finds the page unreadable and reports I4 and
   I11 `unchecked`. A failure of the whole step prints `FAIL invariant-error runner`
   and the tick goes on. In headless mode, a problem seen for the first time
   (`count == 1`) is sent once through `tick._alert`.
9. **STATUS.md.** A new last section "Invariants": one line per open `inv:` problem
   (`- <name> <subject>`), then `- unchecked: <names>` when any, or `- none`.
10. **CODEMAP.** `docs/CODEMAP.md` with the short "Where things go" section from design
    3.3 (`devloop/`, `devloop/state/`, `devloop/dash/`, tests mirror the package).
11. **Contract snapshots** (design 3.5): `devloop-state --help` and each existing
    subcommand's help, one event line, one slice file, a STATUS.md render with the
    existing sections, and `runs.KINDS` plus `runs.KIND_PHASES`.

## Failure modes

| Failure | Result |
|---|---|
| `gh` missing, not logged in, or both GraphQL and the fallback fail | I6, I7, I14 print `UNCHECKED`; their open problems stay open |
| `git fetch` fails for a repo | I2 and I5 for that repo read `unchecked` |
| Questions page missing or unreadable | `reconcile_hold_questions` failure is caught in `_pass`; the page is not written; I4 and I11 read `unchecked`; the other checks run |
| One check raises | `FAIL invariant-error <name>`; that check's open problems stay open; the other checks run |
| Recording a problem raises, or I10 raises | The event offset and its mode are not advanced; the next scan sees the same events, and an I10 finding already open is not counted twice |
| One PR of a repo is red and another cannot be read | The red one fails; the unreadable one is unchecked and its open problem stays open |
| A slice has no merge ledger record and GitHub is unavailable | I2 reads `unchecked` for that slice |
| The whole invariant step raises inside the tick | `FAIL invariant-error runner`; the rest of the tick runs as before |
| No `required_checks` or `gate_status` for a repo | I14 still uses GitHub `isRequired` and BLOCKED |
| `events.jsonl` shorter than the stored offset (rotated or replaced) | Offset resets to the end; nothing checked that tick |
| `invariants` run by hand while a tick runs | The scan lock on `invariants-state.json` serializes them; the second waits for the first |
| The project mode changed since the last scan | I10 table-rule results for moves legal in only one mode read `unchecked` |

## Acceptance tests

New file `tests/devloop/test_invariants.py` (pure checks over hand-built snapshots),
`tests/devloop/test_invariant_probes.py` (git, `gh`, recording, CLI, tick hook), and
`tests/devloop/test_contract_snapshots.py`. Fake `gh` extends `tests/devloop/fakebin/gh`.
Git fixtures use `tests/devloop/gitfix.py`.

| Test | What it proves |
|---|---|
| `test_inv_plan_in_build_phase_fires` | I1 fires for an `X--plan` slice in VERIFY and not for a build slice there |
| `test_inv_document_without_shipped_entry_fires` / `..._with_shipped_entry_passes` | I2 reads the doc at `origin/main` (not the working tree), matches `engine #817`, and respects the 2 h window from the ledger `at`; the merge time stays the same across two scans and after a repeated `devloop-state merged`; a DOCUMENT slice with an open PR and no ledger record reads `unchecked`, not fail |
| `test_inv_waiting_on_answered_question_fires` | I4 fires on the NONFK-OOM text with `ENGINE-PIN--0.28.4` answered, and not when it is unanswered; a wait naming `ENGINE-PIN--0.28.5` (open) does not fire when its sibling `ENGINE-PIN--0.28.4` is answered; a lowercase key written by `notes.ask` fires when answered; a shorthand matching two keys decides nothing |
| `test_inv_gate_branch_lacks_main_fires` | I5 fires when the branch is behind `origin/main` in a temp repo, passes after a merge of main |
| `test_inv_pr_state_mismatch_fires` | I6 fires for a GATE slice whose PR is merged, and for a DONE slice whose PR is open |
| `test_inv_head_mismatch_fires` | I7 fires when the slice head differs from `headRefOid`, passes on an abbreviated match |
| `test_inv_required_check_red_fires` / `test_inv_required_check_red_ignores_optional` | I14 cases from design 10.3 S1: required `compat-preflight` red (with and without BLOCKED); configured name red on UNSTABLE; `gate_status` alone; unlisted red with `isRequired` false passes on UNSTABLE and fires on BLOCKED; both CheckRun and StatusContext; result does not change with `next_action` |
| `test_inv_illegal_move_fires` | I10 fires for VERIFY to GATE in headless mode and passes for it in live mode; a plan slice moved PLAN to DEVELOP fires in both modes; a live VERIFY to GATE followed by a switch to headless before the scan reads `unchecked`, not fail; events before the offset are not checked; the problem stays open after a clean scan |
| `test_inv_held_without_question_fires` | I11 fires for HELD with no `hold_question`, for HELD whose question is missing from the page, and for HELD with an accepted `approve` not applied; it passes for an open question, for an answered `keep-held`, and for a `failed-twice` PARKED slice with an open hold question |
| `test_inv_stale_slice_fires` | I12 fires at 13 h with no run activity, not at 11 h, not when `waiting_on` is set; a run directory with an old mtime and an `out/log` written 1 h ago counts as activity (no fire) |
| `test_inv_orphaned_headless_run_fires` | I15 fires for `exit` without markers in live mode; not for `rejected`; not in headless mode; the slice naming the run fires too |
| `test_inv_pr_shared_fires` | I16 fires for two open slices on engine #828; not when one is DONE |
| `test_every_invariant_has_a_firing_test` | Guard: each enabled `INVARIANTS` entry has `test_inv_<name with underscores>_fires` in the test module |
| `test_graphql_failure_falls_back_per_pr` | A failed GraphQL call uses one `gh pr view` per PR and still decides I6, I7 and I14 |
| `test_github_failure_reads_unchecked_not_pass` | Both GitHub paths failing gives `UNCHECKED` for I6, I7, I14, and keeps their open problems open |
| `test_fetch_failure_reads_unchecked` | A failed fetch gives `unchecked` for I2 and I5 |
| `test_check_exception_does_not_stop_others` | A check that raises prints `FAIL invariant-error <name>`, the other checks still report, and an open problem of the raising check, seeded before the scan, is still open after it |
| `test_record_failure_keeps_event_offset` | When a problem write raises during recording (including after `problems.json` is saved and before its Markdown render), the offset in `invariants-state.json` is unchanged, a retry scan reports the same I10 finding, its count is 1, and the headless alert fires once |
| `test_i10_error_keeps_offset_and_mode` | When I10 raises on a batch, the stored offset and mode are unchanged, and a retry with the fault removed reports an illegal move from that batch |
| `test_mixed_fail_and_unchecked_in_one_check` | In one scan, I14 fails for a red PR and reads unchecked for a PR with a missing page of contexts: the red one is recorded, and a seeded open problem for the unreadable one stays open |
| `test_tick_survives_damaged_questions_page` | In live mode, `tick._pass` with a held slice and a questions page with an unmatched marker finishes, leaves the page bytes unchanged, reports I4 and I11 `unchecked`, and I16 still fires |
| `test_problem_closes_when_invariant_passes` | A fixed I16 pair closes `inv:pr-shared:engine-828` on the next run |
| `test_invariants_cli_exit_codes` | Exit 3 with `FAIL` lines on a failure, exit 0 on a clean store, `--json` has the same results |
| `test_tick_runs_invariants_in_live_mode` | A live-mode tick prints the `FAIL` lines and writes the STATUS.md "Invariants" section, and a check error does not fail the tick |
| `test_phases_imports_no_devloop_modules` | `state/phases.py` and `state/invariants.py` import only `devloop.scrub` and each other, and `state/probes.py` imports only `devloop.store`, `devloop.project`, `devloop.scrub` and `devloop.state` |
| `test_live_state_copy_finds_todays_cases` | Golden test on a scrubbed copy of the 2026-11-27 state: the known findings in design 1.3 for every enabled check, with a fixed clock, synthetic rollups and git refs, and a fixed event offset |
| `test_contract_snapshots` | The frozen surfaces in design 3.5 are unchanged by this slice |

Fail-before: every `test_inv_*_fires` test and the golden test fail on `dc1e0b3`
because `devloop.state` does not exist. The contract snapshots pass before and after,
which is their purpose.

The golden fixture goes in `tests/devloop/fixtures/run_status_2026_11_27/`, built from
`/home/cam/scratch/runstatus-s0/statecopy/decoy/`. Keep only the structure the tests
need. Replace every free-text value (`next_action`, `waiting_on`, `park_reason`,
question text) with a short synthetic line that keeps the words the checks read.
Review the fixture diff for real text before the commit (design V2-LOG 3).

**Mutations** (added to `tests/devloop/mutations.sh`; each must go red):
I5 returns no failures; the GitHub error path returns pass; ignore `isRequired`;
ignore BLOCKED; treat every red optional check as required; I15 treats `rejected` as not
applied; I10 closes its problem on a clean tick; write the offset before recording;
close a raising check's problems; I4 matches a key prefix instead of the full key; delete
`test_inv_pr_shared_fires` (the guard goes red).

## Design notes

New structure: the `devloop/state/` sub-package (design 3.2). The top level is over the
fan-out limit, so no new top-level modules. Pattern: a registry of checks (one list,
one firing test per entry, enforced by the guard test) over a typed snapshot. Facts live
in one place each: the checks and their texts in `INVARIANTS`, the live move additions
in `phases.py`, the probe cache and offset in `invariants-state.json`.

Choke point: every invariant is an `INVARIANTS` entry, `invariants.run` is the only
runner, and `check.run_invariants` is the only entry for the tick and the command. Guard: `test_every_invariant_has_a_firing_test`. Mutation: delete one firing
test.

## Placement

| New file | Directory | Map line (added by this slice in `docs/CODEMAP.md`) | Sits beside |
|---|---|---|---|
| `__init__.py`, `phases.py` | `devloop/state/` | "state rules, storage, run records and invariants go in `devloop/state/`" | `devloop/slices.py` |
| `invariants.py`, `probes.py` | `devloop/state/` | same | `devloop/check.py` |
| `test_invariants.py`, `test_invariant_probes.py`, `test_contract_snapshots.py` | `tests/devloop/` | "tests mirror the package" | `tests/devloop/test_tick.py` |
| fixture directory | `tests/devloop/fixtures/` | same | `tests/devloop/fakebin/` |
| `CODEMAP.md` | `docs/` | new file; it is the map | `docs/plans/` |

## Files touched and size

New: the four `devloop/state/` modules, three test files, the fixture directory,
`docs/CODEMAP.md`. Changed: `devloop/check.py` (`run_invariants` and `Sources`, about 40 lines),
`devloop/tick.py` (hook and the reconcile catch, about 20 lines),
`devloop/status.py` (section, about 15 lines), `devloop/state_cli.py` (subparser, about
15 lines), `tests/devloop/fakebin/gh` (GraphQL reply), `tests/devloop/mutations.sh`,
`README.md` (the `invariants` command). Size from design 10.3: about 380 source lines and
380 test lines, fixture not counted. New public names: `devloop-state <p> invariants`,
the `devloop.state` package, the `inv:` problem key prefix, `invariants-state.json`.
A build past about 500 source lines stops and explains.

## Test commands

Run from the slice worktree. Tests run through the box-wide lock:

- T0 per edit: `~/bin/pytest-one /home/cam/dev-loop-plugin/.venv/bin/python
  tests/devloop/test_invariants.py tests/devloop/test_invariant_probes.py -q`
- T1 per commit and slice head: the T0 files plus `tests/devloop/test_tick.py
  tests/devloop/test_snapshot_status.py tests/devloop/test_contract_snapshots.py
  tests/test_loop_state_cli.py tests/devloop/dash -q`
- Lint before each commit: `ruff check hooks/ devloop/ tests/ conftest.py` and
  `ruff format --check hooks/ devloop/ tests/ conftest.py` (CI pins ruff 0.17.6).
- Mutations at the gate: `PYTHON=/home/cam/dev-loop-plugin/.venv/bin/python
  tests/devloop/mutations.sh` (the S1 entries must be killed; set `PYTHON` because a new
  worktree has no `.venv`).
- No full suite: no escalation trigger (no schema, lock, test config or frozen contract
  change). CI runs the full plugin suite on the PR.

## Done when

1. The PR is green in CI and Codex returns GO or GO-WITH-FIXES with the fixes made.
2. After merge and `devloop-install` from main, `devloop-state decoy invariants
   --no-github` exits 3 and lists at least I1 for the plan slices in VERIFY, I15 for the
   orphaned runs, and I16 for #828 and #829, if those rows are still in that state.
   Report the real list; do not edit state to make it match.
3. The next `devloop-tick decoy` prints the `FAIL` lines and STATUS.md has the
   "Invariants" section.
4. README command docs and the design plan's status line are updated in the PR.

# Slice 2: RUN-STATUS--DASH-GOAL, goal reader fixes (R1)

## Guarantee and non-goals

**Guarantee.** A goal title with any text renders: the page and `/api/state` never
return 500 because of it. A bad `goal` config shows as a damaged source
(`roadmap-goal`), never a crash. Every group file in the goal ref is counted, whatever
its name. The rows-left count reads the State column of each table. The page always
carries the write token, so a script can post to `/act/*` with no questions on the
page.

**Non-goals.** No new config validation in `project.py`. No change to the count rules
(CLOSED prefix, `#` and empty rows skipped). No change to the top bar layout. No new
buttons.

## The five bugs, the root cause, and the fix

| # | Bug | Root cause | Fix |
|---|---|---|---|
| B1 | A goal title with a commit id (`... 1a2b3c4d`) or two spaces gives 500 on `/` and `/api/state` | view.py:1286 puts `g["title"]` into `kpi.goal_title` raw. The `line` kind in `_seal` requires `scrub(value) == value`; scrub turns hex into `[ref]` and joins spaces, so the seal raises `ViewError` | Pass the title through `_plain_line(g.get("title"), roadmap.TITLE_LIMIT)`, as every other loop-written line is |
| B2 | A `goal` config with no `section` (or no `title`) raises `KeyError` out of the view; `goal: "V1"` or a list raises `AttributeError`; `goal: {}` silently shows nothing | `roadmap.goal` indexes `g["section"]` and `g["title"]` and calls `g.get` on any value; `_try` catches `OSError`, `ValueError`, `TypeError`, not `KeyError` or `AttributeError`; `if not g` treats `{}` as absent | `goal` returns None only when the `goal` key is absent or null. Any other value must be a dict with string `title` and `section`, else `ValueError("goal needs title and section")`. The same for a missing `roadmap.path` when `goal.repo` is not set. `_try` then marks `roadmap-goal` damaged |
| B3 | A group file with a space in its name drops the whole goal | `ls-tree --name-only` output is split on whitespace, so `run two.md` becomes `run` and `two.md`, and `git show` of `two.md` fails | Use `ls-tree -z --name-only` and split on `"\0"`, dropping the empty last item |
| B4 | Rows left is wrong when one heading has two tables with State in different columns | `count_section` resets `col` only at a `##` heading, so the second table uses the first table's State index | Reset `col` to None on every line that is not a table line, so each table finds its own header |
| B5 | With no answerable or decided questions, the page has no write token, so a script cannot post `/act/pause`, `/act/resume` or `/act/tick` | The only carriers of the token were the question forms and the removed pause and tick buttons; `controls()` ignores its `token` argument | `controls()` always emits `<input type="hidden" name="t" value="...">` inside the controls block. The token comes from the server argument, as for the forms |

## Failure modes

| Failure | Result |
|---|---|
| Goal title is not a string (a number in JSON) | `ValueError` in `roadmap.goal`; `roadmap-goal` shows as a damaged source; the rest of the page renders |
| Title is only a commit id or a path | It renders as `[ref]` |
| `goal.ref` does not exist | Unchanged: `OSError`, `roadmap-goal` damaged (existing test) |
| A group file is not valid UTF-8 | Unchanged: decoded with replace |
| Token in the page | Unchanged exposure: the page already carries it when there are forms, and the page is served with no-store |

## Acceptance tests

Each test fails on `dc1e0b3` and passes after the fix.

| Test | File | What it proves |
|---|---|---|
| `test_goal_title_with_commit_id_and_double_space_renders` | `tests/devloop/dash/test_goal.py` | With goal title `"Ship  V1 at 1a2b3c4d5e"`, `view.build_view` succeeds, `kpi.goal_title == "Ship V1 at [ref]"`, `call(srv, "/")` returns 200, and `call(srv, "/api/state")` returns 200 with that title in its JSON `kpi` (B1) |
| `test_goal_without_section_marks_source_damaged` | same | `roadmap.goal` raises `ValueError` for a config with repo and ref and no section, for no title, for a numeric title, for `goal: "V1"`, for a list and for `{}`; for each, `build_view` succeeds, the sources list shows the public label for `roadmap-goal` from `words.FILES`, and the top bar has no goal; an absent `goal` key still gives None with no damaged source (B2) |
| `test_goal_counts_group_file_with_space_in_name` | same | A ref with `run.md` and `run two.md` counts rows from both files (B3) |
| `test_count_section_reads_each_tables_state_column` | same | One `## 1.0` heading with two tables, State in column 4 then column 2: the count matches each table's own State cells (B4) |
| `test_page_without_questions_carries_write_token` | `tests/devloop/dash/test_controls.py` | The test first removes the fixture's seeded `q-owner` question (or uses an empty project), so no question form can carry the token. Then `render_page` has exactly one hidden `t` input equal to the server token; a POST to `/act/pause` with the token read from `GET /` succeeds and writes PAUSE (B5) |

Existing tests that must stay green: all of `tests/devloop/dash/test_goal.py` and
`test_controls.py` (including `test_every_post_route_refuses_bad_token_or_origin` and
the redaction tests that check the token never appears in other routes' output).

**Mutations** (added to `tests/devloop/mutations.sh`): drop `_plain_line` from the goal
title; drop the `col = None` reset; drop `-z` from `ls-tree`; remove the hidden input
from `controls()`.

## Design notes

None: no new structure. Each fix moves the code onto a rule that already exists
(`_plain_line` for loop-written text, `_try` error types for damaged sources, git `-z`
for names, the token passed in from the server).

## Files touched and size

`devloop/dash/view.py` (1 line), `devloop/dash/roadmap.py` (about 12 lines),
`devloop/dash/render_control.py` (about 3 lines and the comment), `tests/devloop/dash/test_goal.py`,
`tests/devloop/dash/test_controls.py`, `tests/devloop/mutations.sh`. About 20 source lines
and 90 test lines. No new public names. No new files.

## Test commands

- T0 per edit: `~/bin/pytest-one /home/cam/dev-loop-plugin/.venv/bin/python
  tests/devloop/dash/test_goal.py tests/devloop/dash/test_controls.py -q`
- T1 per commit and slice head: `~/bin/pytest-one /home/cam/dev-loop-plugin/.venv/bin/python
  tests/devloop/dash tests/devloop/test_dash_server.py tests/devloop/test_dash_view.py
  tests/devloop/test_dash_render.py -q`
- Lint: the two ruff commands above.
- Mutations at the gate: `PYTHON=/home/cam/dev-loop-plugin/.venv/bin/python
  tests/devloop/mutations.sh` (the four DASH-GOAL entries).
- No full suite: no escalation trigger.

## Done when

1. The PR is green in CI and Codex returns GO or GO-WITH-FIXES with the fixes made.
2. After merge, the live dashboard is restarted from main (it runs today from
   `.worktrees/dash-mc`), and `/` returns 200 with the goal in the top bar.
3. The S0c PR's "Known issues" items B1 to B5 are marked fixed in the slice record.

# Slices

Build order and merge:

- Two builders, two worktrees from `origin/main` (`feat/run-status-s1`,
  `fix/dash-goal`). They share no source file. Both add lines to
  `tests/devloop/mutations.sh`: on the second merge keep both sets.
- Commits: Conventional Commits subject, final line `cam`, no body unless it explains
  why. Builders run T0 and lint; the orchestrator runs T1 on the slice head and the
  mutations at review.
- Merge each by PR on Codex GO and green CI, then the section-complete Slack message.

# Reuse inventory

| Need | Existing code | Use |
|---|---|---|
| Problem records | `notes.problem`, `notes.problem_close`, `problems.json` | Reuse as is; keys `inv:<name>:<subject>` |
| Locked JSON state | `store.locked`, `store.read_json`, `store.write_json` | For `invariants-state.json` |
| Repo, base, slug, required checks | `merge.repo_settings` | I5, I6, I7, I14 |
| Abbreviated head compare | the merge head comparison in `merge.py` | I7 |
| Hold question lift rule | `notes._lifts_hold`, `notes.load_questions` | I4, I11 |
| Headless move table | `slices.TRANSITIONS`, `slices.ACTIVE` | I10, I12 (passed in, not imported by `phases.py`) |
| Alert dedupe | `tick._alert` | First sighting, headless only |
| Merge confirmation and time | `board.merge_records` (`merges.json`, board.py:178) | I2 |
| Run activity files | the files `wrap.py:62` watches | I12 |
| Text rule for loop-written lines | `view._plain_line` (`live.view_line`) | B1 |
| Damaged-source reporting | `view._try` | B2 |

# Frozen contracts

Unchanged by both slices: every existing `devloop-state` command (name, arguments,
stdout and exit codes 0, 2, 3), the `events.jsonl` line format, the headless run
directory layout, `runs.KINDS` and `runs.KIND_PHASES`, the slice JSON fields, the
questions page format, the existing STATUS.md sections (the new section is added last),
the dashboard routes and the `kpi` schema keys. S1 adds `test_contract_snapshots` to pin
them. DASH-GOAL changes no route, schema key or form field name.

# Enumerations

Line citations are to origin/main `dc1e0b3`.

## Exit paths

- `invariants` exits 0 (no failures; `UNCHECKED` lines allowed), 2 (usage) or 3 (any
  `FAIL`). Exit 3 is the code `state_cli.py` already uses for a refusal
  (state_cli.py:295); the command returns it directly and prints no `REFUSED:` line.
- The tick hook never changes the tick's exit code (`tick.tick` at tick.py:259 returns
  0). A check that raises becomes a result; the whole step that raises prints one line.
- DASH-GOAL: a `ValueError` from `roadmap.goal` is caught by `view._try` (view.py:445)
  and marks `roadmap-goal` damaged.

## Routes

- S1: two callers, the tick hook in `tick._pass` (tick.py:195) and the `invariants`
  command. Both call `check.run_invariants`, which runs snapshot, checks and recording
  under one lock.
- DASH-GOAL: `/` and `/fragment` render the top bar and controls
  (`render.render_fragment`, render.py:239); `/api/state` returns the sealed view. All
  go through `view.build_view` (goal at view.py:1284), so B1 and B2 are fixed for all
  routes by one change each.

## FK shapes

- None new. A slice `repo` names a `cfg.repos` entry (`merge.repo_settings`,
  merge.py:83). A slice whose repo is not configured is skipped by the git and GitHub
  checks and reported `unchecked`.
- A `hold:<key>` question names a slice key by value (I11). A PR is shared by value
  `(repo, pr)` (I16).

## Fields

- Slice (`slices._FIELDS`, slices.py:181): `key`, `phase`, `repo`, `pr`, `branch`,
  `head`, `waiting_on`, `next_action`, `run`, `park_reason`, `last_moved_at`,
  `evidence`.
- Event: `kind`, `key`, `from`, `to`, `at` (`slice-moved` from `slices._move`,
  slices.py:979). I2 does not read the `merged` event.
- Merge ledger record (`board.record_merge`, board.py:182): `key`, `pr`, `at`.
- Question: `key`, answer state, choice (`notes.load_questions`, notes.py:377).
- Goal config: `title`, `section`, `repo`, `ref`, `groups` (`roadmap.goal`).

## Output surfaces

- Tick stdout and `invariants` stdout: invariant names, slice keys, run ids, `repo-pr`.
- `problems.json` via `notes.problem` (notes.py:158), shown by STATUS.md "Known
  problems" (status.py:143) and the dashboard problems list.
- STATUS.md "Invariants", the new last section of `status.render_status` (status.py:110).
- Slack in headless mode only, through `tick._alert` (tick.py:101).
- DASH-GOAL: `kpi.goal_title` (sealed `line?`), the hidden `t` input in the controls
  block (`render_control.controls`, render_control.py:127).

# Defect classes

| # | Class | Where here | Closed by | Test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | `FAIL` lines, problem texts, the goal title | subjects are keys and ids only; problem texts fixed per registry entry; B1 sends the title through `_plain_line` | `test_invariants_cli_exit_codes` checks line shape; `test_goal_title_with_commit_id_and_double_space_renders` | drop `_plain_line` from the goal title |
| 2 | Cleanup missing on an exit path | lock files for `invariants-state.json` | `store.locked` context manager | `test_check_exception_does_not_stop_others` | none: no new resource |
| 3 | State machine and concurrency | I10 move table; two writers of `invariants-state.json` | `live_moves` table; writes under `store.locked`; state kept out of `tick-state.json` | `test_inv_illegal_move_fires` | I10 closes its problem on a clean tick |
| 4 | Route parity and silent fallback | GraphQL against `gh pr view`; tick against the command | one runner for both routes; GitHub failure reads `unchecked` | `test_graphql_failure_falls_back_per_pr`, `test_github_failure_reads_unchecked_not_pass` | GitHub error path returns pass |
| 5 | Referential integrity | slice repo against `cfg.repos`; PR shared by two slices | I16; unknown repo reads `unchecked` | `test_inv_pr_shared_fires` | none beyond the registry guard |
| 6 | Untrusted producer | `gh` JSON, events, free-text `waiting_on` | parse into typed fields; missing fields read `unchecked`; I4 matches only key-like tokens | `test_inv_required_check_red_*`, `test_inv_waiting_on_answered_question_fires` | ignore `isRequired` |
| 7 | Check then use (TOCTOU) | fetch stamp then fetch; offset then read | stamps and offset read and written in one locked section | `test_inv_illegal_move_fires` (offset) | none: read-only checks |
| 8 | Weak tests and overclaimed evidence | firing tests per invariant; golden test | registry guard; golden test asserts the known findings | `test_every_invariant_has_a_firing_test` | delete `test_inv_pr_shared_fires` |
| 9 | Behavior-preserving refactor drift | none: S1 moves no code; DASH-GOAL changes behavior on purpose | not applicable | existing dash tests stay green | none |
| 10 | Frozen contract drift | CLI help, event line, slice file, STATUS.md, headless tables | additive changes only | `test_contract_snapshots` | none: the snapshot itself is the guard |

# Pre-mortem

1. **The invariants fire on normal state and the orchestrator learns to ignore them.**
   Check: the golden test must show only the known cases; a false positive is fixed by a
   tighter rule, never by removing the check.
2. **The tick gets slow.** Fetches are reused for 5 minutes and GitHub results for 10.
   Check: the builder reports the tick time on the live state copy before and after.
3. **`gh` breaks and every GitHub check reads pass.** Check:
   `test_github_failure_reads_unchecked_not_pass` and its mutation.
4. **The goal fix hides a real config error.** Check: B2 shows `roadmap-goal` as a
   damaged source on the page, so the owner still sees it.

# V2 log

- **V2-LOG A. Config validation for `goal`.** `project.py` could refuse a bad `goal`
  block at load time. B2 only stops the crash.
- **V2-LOG B. I10 history replay.** S1 checks moves only from the first run onward. A
  replay of the 100 old moves with their recorded mode waits for S2's event fields.
- **V2-LOG C. I2 labels.** I2 matches the repo name (`engine #N`, `cli #N`). A repo whose
  shipped-log label differs from its config name needs a `label` key.
- **V2-LOG D. Headless snapshot on a damaged questions page.** In headless mode,
  `snapshot.build` reads the page again after the invariants run and can still end the
  tick. The invariants have already run and printed by then, so S1's guarantee holds.
  The headless read boundary is a separate fix (Codex round 2).
- **V2-LOG E. I12 run startup.** Add the dispatch `started_at` to the I12 activity
  times, so a run that has not opened `out/log` yet counts as activity (Codex round 2).
- Design V2-LOG 2 (I5 on VERIFY) and 3 (fixture rebuild script) stay open.
