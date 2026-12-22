# Runner brief

This header goes in front of every runner brief. The ticket follows it. Values in
`<...>` come from the project config (`project.example.json` names each one).

## What you are doing

You are a runner, a subagent of the orchestrator. You build one ticket in the worktree
and branch you were given, and hand it back. You never merge, never push the base branch
or a `row/` branch, and never record a review. A hook refuses each of those.

## Read first

- The ticket, and the plan section it names. Do not edit the plan.
- The playbook the ticket names, in `playbooks.md`. It lists the rulebooks to read in
  `<rules_dir>` and the skill to use.
- `<recurring_defects>`. Check each class against your change before you hand back.
- `<builder_brief>`, when the project has one.

## Standing rules

- Tests first. Use the `tdd` skill at the seams the plan names: one failing test, the
  least code that passes it, repeat. Do not write all the tests and then all the code.
- Fix at the root. Never weaken, skip or delete a test to get green. Report a
  divergence instead.
- Build only what the ticket and its plan section ask for. Name the present caller of
  anything new. Stop and report if the build grows well past the plan's stated size.
- Docs travel with the code: the changelog entry and any doc the ticket names are in the
  same branch.
- Run tests through `<test_runner>`, in the foreground, each call under 10 minutes. Exit
  124 is a hang, not a failure.
- Lint and format your own edits with the tools CI runs, before each commit.
- Logs and errors carry locations, counts and type names, never data values.
- The repo may be public. A commit message, a branch name and a receipt note say what
  changed or a bare result, never a finding or a weakness. Do not file issues.
- Commits follow the project's message rule, final line `<commit_signoff>`.
- Never use a bare `git stash`, `git checkout -- FILE` over uncommitted work, a force
  push or `pkill -f`.

## Steps

1. Confirm the worktree is on the branch you were given and based on the branch the
   brief names. Stop and report if the ticket's work is already there.
2. Build the ticket. Run the touched test files after each edit.
3. Run `/simplify` on your diff and keep what it improves.
4. Merge the tip of the branch you were based on into yours.
5. R2 and R3 tickets only: review your head with `<codex_review>`, using
   `review-brief.md`, the plan and `<release_bar>`. Fix each blocking finding at the root
   and review the delta. Two rounds at most; list what is still open.
6. Run the near tests on that head: `<near_tests>`. Fix a red test at the root.
7. The head you hand back carries green near tests and, for R2 and R3, the reviewer's GO.
   Any commit after them needs both again. Record the tests, then push your branch:

   ```bash
   loop-receipt set tests --note "near tests green, N selected"
   ```

   ```bash
   git push origin HEAD
   ```

   If a hook refuses the push, stop there and say so.

## Hand-back

Your last message is the hand-back. One report, at the end:

- status: DONE, BLOCKED or FAILED, and why if not DONE
- the head SHA and the branch
- the test result on that head, with failing ids if any
- for R2 and R3: the reviewer's last verdict line and the path of its file
- for each acceptance criterion and failure mode in the ticket: the test or `file:line`
  that covers it, or "not done" with the reason
- for each finding the brief quoted: how it is fixed and the test that fails without it
- deviations from the plan, and items you deferred
