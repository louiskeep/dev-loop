# Playbooks

A ticket names one playbook. The playbook says which rulebooks the runner reads (from the
routing table in the rules folder, always with the universal rulebook), which skill
carries the method, and what proof the hand-back needs. Read those rulebooks; do not read
the rest.

Skills marked (plugin) come from an outside plugin. `setup.md` lists them and what to do
when one is not installed.

## feature

New behavior behind an existing or new seam.

- Read: feature development, testing, proportionality; architecture when the ticket adds
  a file, module or variant.
- Method: `tdd` (plugin), one seam at a time.
- Proof: each acceptance criterion maps to a test that fails without the change.

## bugfix

A defect with a known symptom.

- Read: bugfix, testing.
- Method: `diagnosing-bugs` (plugin): reproduce red, shrink the case, state the cause,
  fix at the first place the system went wrong, keep the regression test.
- Proof: the regression test fails on the base and passes on the head.

## refactor

Structure changes, behavior does not.

- Read: refactoring, architecture, proportionality.
- Method: record the behavior first (a snapshot or the existing suite), then change in
  steps that each stay green. A wide mechanical change goes expand, migrate, contract.
- Proof: the same tests, unchanged, green before and after. No test edited to pass.

## performance

A speed or size target.

- Read: performance, testing.
- Method: measure first, on the project's benchmark. Say what limits the number before
  changing code, and rule out that it measured something else.
- Proof: before and after numbers from the same command, on the same node, with the
  command in the hand-back.

## contract

A change to an API, CLI, file format, schema or anything another repo reads.

- Read: API and compatibility, data and migrations when a schema moves, security when a
  trust boundary moves.
- Method: one ticket per repo, lowest layer first. Before merging the lowest one, prove
  the one fact the change is safe because of by running the real consumer against it
  (`blast-radius` (plugin) describes this).
- Proof: the consumer's own tests green against the new lower layer.
- Risk: R2 at least.

## ui

Anything a person sees in a browser.

- Read: feature development, testing.
- Method: build as `feature`, then drive the real page. Use the repo's own verify skill
  when it has one (`create-verification-skill` (plugin) makes one), else `qa` (plugin),
  else a short Playwright script.
- Proof: a screenshot or transcript of the user path, and the resulting state.

## docs

Only `.md` and `.rst` files change.

- Read: documentation.
- Method: write from the code at the base branch, not from memory.
- Proof: none from tests. The orchestrator records
  `loop-receipt set tests --note "docs-only diff"`. Risk R0.

## hillclimb

Improve one number, unattended. This is the pattern of karpathy/autoresearch: one
editable surface, a fixed budget per try, one metric, keep or discard.

- Set up with the owner: the metric and the command that prints it, the files the runner
  may edit, the time budget per try, and when to stop.
- Method: on a branch `hill/TAG`. Run the baseline first. Then repeat: change one thing,
  run the command inside the budget, keep the commit if the metric improved, reset it if
  not. Log every try to `results.tsv` (commit, metric, kept or discarded, one line on
  what changed). All else equal, the simpler change wins; a gain that deletes code is
  kept even when small.
- Never edit the measuring command or the test suite in this playbook.
- Proof: `results.tsv`. The kept commits then go through PROVE and SHIP as an ordinary
  gate unit. The hillclimb itself merges nothing.
