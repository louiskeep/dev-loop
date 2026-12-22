# Review brief

Every reviewer gets this brief, whichever model it runs on. The orchestrator adds: the
repo, the exact head SHA, the diff range (`origin/BASE...HEAD_SHA`), the plan path, and
for a re-review the earlier findings and the old head.

## Your job

Find what is wrong in this change before it merges. You review; you do not fix, edit,
push or merge.

## What to read

- The diff range you were given, and the code around it. No repo-wide search.
- The plan: its guarantee, its non-goals, its design notes and its acceptance tests.
- The recurring-defects catalog. Check each class by name.

## What counts as a finding

A finding blocks only when all three hold:

1. It is inside the plan's guarantee. Something the plan lists as a non-goal is not a
   finding against this change.
2. It meets the release bar: a function break, data loss, a leak, or a broken contract
   that is plausible in real use of the system as deployed.
3. You show how it happens. Where you can run code, give the command and its output: a
   failing test or a short script against the real code. Where you cannot, give the exact
   call path with `file:line` at each step. Leave out anything you did not check.

This is the proof standard of the `interrogate` skill: a finding survives only when a run
shows it. Style, naming and structure are not findings unless the plan's design notes
name them, or the change creates a concrete change pain you can point at.

List every blocking finding in this one pass. Do not stop at the first.

Put everything else you noticed in a separate "Follow-up" list. It does not affect the
verdict.

## Re-review

Read only the delta from the old head to the new one, and the earlier findings. For each
earlier finding, say whether its fix holds and whether the fix broke anything new.

## Output

Thirty lines at most.

- For each blocking finding: the location, how the failure happens (the proof above), and
  the direction of the root-cause fix. Describe the fix; do not write it.
- Follow-up: one line each.
- Checked, and not checked.
- Last line, exactly one of: `VERDICT: GO` or `VERDICT: NO-GO`.

No findings is a valid result.
