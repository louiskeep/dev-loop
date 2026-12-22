# dev-loop

dev-loop is a Claude Code plugin. One orchestrator session runs development work for a
project, with runners as its subagents. The loop has five steps: align, slice, build,
prove, ship.

The plugin keeps no state. Tickets are GitHub issues in one private tracker repo, slices
are pull requests, risk is a label, and review and test results are commit statuses on
the exact head. A code repo can be public: nothing but the change itself is written
there.

## What is in it

| Path | What it is |
|---|---|
| `skills/dev-loop/SKILL.md` | The procedure the orchestrator follows |
| `skills/dev-loop/runner-brief.md` | The header of every runner's brief |
| `skills/dev-loop/review-brief.md` | The brief for every reviewer |
| `skills/dev-loop/playbooks.md` | One short recipe per kind of work |
| `skills/dev-loop/setup.md` | Setup, the outside skills the loop uses, and the move from the old loop |
| `agents/dennis.md` | The second reviewer for R2 and R3 work |
| `hooks/loop_guard.py` | Refuses a push to a base branch and a merge without receipts |
| `hooks/test_guard.py` | Flags an edit that weakens a test |
| `bin/loop-receipt` | Records and checks receipts |

## Start

Follow `skills/dev-loop/setup.md` once. Then, in a Claude Code session in the project:

> Start the dev loop.

## Receipts

A receipt is a commit status named `loop/NAME` on one commit. A new commit has none, so
a fix after a review always needs a new review.

```bash
loop-receipt set tests --note "near tests green, 212 selected"
```

```bash
loop-receipt check --pr 41
```

| Risk label | Receipts needed to merge |
|---|---|
| `risk:R0` | `tests` |
| `risk:R1` | `tests`, `review-codex` |
| `risk:R2` | `tests`, `review-codex`, `review-dennis` |
| `risk:R3` | the R2 set, plus `owner` |

The project config can change the table (`gates`).

## What the hooks enforce

- With a `tracker` repo configured, issues are filed only there.
- Nothing pushes to a base branch. Work lands through a pull request.
- A subagent never merges, never pushes a `row/` branch, and records only `tests`.
- The orchestrator merges with `gh pr merge N --squash --match-head-commit SHA`, run by
  itself. The hook reads the pull request's risk label and the receipts on that commit,
  and refuses the merge with the reason when one is missing.
- `test_guard` logs an edit that removes an assertion or adds a skip in a test file. It
  warns by default; set `test_guard_mode` to `block` in a repo's `.loop-config.json`.

This is not a security boundary. The hooks run only inside Claude Code, they do not
chase obfuscated commands, and a receipt is a record, not proof that a review was good.
Set branch protection on the remote: require a pull request, CI, and `loop/tests`.

## Tests

```bash
uv run --python 3.11 --with pytest -- pytest -q
```

## Design

`docs/specs/2026-12-22-dev-loop-v2-design.md` compares this loop with the one it
replaced and lists what is not yet proven. The old plans are in `docs/archive/`.
