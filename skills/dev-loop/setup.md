# Setup

Do this once per project. Each step says how to check it.

## 1. Install

```bash
claude plugin marketplace add louiskeep/dev-loop
```

```bash
claude plugin install dev-loop@cam-dev-loop
```

Put `bin/loop-receipt` from the plugin folder on `PATH` (a symlink in `~/bin` is
enough). Check: `loop-receipt --help` prints its four commands.

## 2. Project config

Copy `project.example.json` to `~/.config/devloop/project.json` and fill it in. To keep
more than one project, point `DEVLOOP_PROJECT` at the file for the session.

The hook and `loop-receipt` read four keys: `tracker` (the private repo for issues; with
it set, the hook refuses an issue filed anywhere else), `repos` (each `base` branch is protected,
and the merge rule covers only the repos named here), `gates` (the receipts each risk
needs) and `integration_prefix`. The rest are values the
orchestrator and the runner brief use: commands, paths and capacity. A config file that
cannot be parsed stops every push and merge until it is fixed.

## 3. GitHub

In the tracker repo, which must be private:

- Labels: `risk:R0`, `risk:R1`, `risk:R2`, `risk:R3`, `ready-for-agent`, `needs-owner`,
  `loop:follow-up`.

In each code repo:

- Labels: `risk:R0`, `risk:R1`, `risk:R2`, `risk:R3`. The merge hook reads the risk from
  the pull request.
- If the repo is public and has an issue tracker of its own, that tracker is for users.
  The loop files nothing there.
- The `gh` login must be able to write commit statuses and merge pull requests.
- Branch protection on the base branch: require a pull request, require CI, and require
  the status `loop/tests`. GitHub cannot vary required statuses by label, so the review
  receipts for each risk are checked by the plugin's hook, not by the server. The hook
  stops an accident, not a determined bypass.

Check: `loop-receipt show` in a clone runs without an error.

## 4. Per repo, once

- `GLOSSARY.md` at the root: the project's words, one line each. The `domain-modeling`
  skill keeps it current. Plans, tickets and tests use these words.
- A verify skill for any repo with a UI or a CLI a person drives
  (`create-verification-skill`).
- The repo's own `CLAUDE.md` stays short: pointers to the code map and the rules folder.

## 5. Outside skills

The loop names these skills at the step that uses them. Each row says what to do when the
plugin is not installed, so a missing plugin never stops the loop: the rule the step needs
is written in the loop's own files, and the outside skill is the fuller method.

| Skill | From | Used at | Who runs it | Without it |
|---|---|---|---|---|
| `grill-with-docs` | mattpocock-skills | ALIGN | the owner types it | the orchestrator files the open decisions as one `needs-owner` issue |
| `domain-modeling` | mattpocock-skills | ALIGN | the model | edit `GLOSSARY.md` by hand |
| `to-tickets` | mattpocock-skills | SLICE | the owner types it, or the orchestrator follows its rules | the rules are in `SKILL.md`, step 2 |
| `tdd` | mattpocock-skills | BUILD | the runner | the testing rulebook |
| `diagnosing-bugs` | mattpocock-skills | bugfix playbook | the runner | the bugfix rulebook |
| `correct` | pstack | LEARN | the orchestrator reads it | the order is in `SKILL.md`, LEARN |
| `interrogate` | pstack | a contested R2 design | the owner types it | the two plan reviewers |
| `blast-radius` | pstack | contract playbook | the runner reads it | the playbook's own steps |
| `create-verification-skill` | pstack | setup, step 4 | the owner types it | a short Playwright script per check |
| `qa` | gstack | ui playbook | the runner | the repo's verify skill |
| `/simplify`, `/code-review`, `/loop` | Claude Code | BUILD, PROVE, heartbeat | built in | always present |

Install:

```bash
claude plugin install mattpocock-skills@claude-plugins-official
```

```bash
claude plugin marketplace add cursor/plugins
```

```bash
claude plugin install pstack@cursor-plugins
```

Notes that matter in practice:

- Skills the table marks "the owner types it" set `disable-model-invocation`, so the
  model cannot start them with the Skill tool. In Claude Code the orchestrator reads the
  skill's `SKILL.md` from the plugin folder and follows it; pstack's own
  `docs/harness/claude-code.md` says the same.
- pstack is written for Cursor. Its review panels name models Claude Code does not have.
  The loop's cross-model review is the project's own command, not pstack's.
- gstack needs Bun and its own setup step, and its skills run a start-up script. Install
  it only for the `qa` skill, and only if the repo's verify skill is not enough.
- Run `/setup-matt-pocock-skills` once per repo, choose GitHub as the tracker and name
  the tracker repo, so `to-tickets` files issues there with the `ready-for-agent` label.

## 6. Moving from the old loop

The old loop kept state in `~/.local/state/devloop/` and installed commands and hooks
outside the plugin. Remove them, or they will block the new flow:

1. Stop the old heartbeat. Run `devloop-cron remove PROJECT` and
   `devloop-dash PROJECT --stop` while those commands still exist.
2. Finish or re-file what is in flight. A slice in review finishes under the old rules
   on its open pull request: record its receipts with `loop-receipt set` on the head the
   reviewers passed, add its `risk:Rn` label, and merge. A slice not yet built becomes a
   ticket.
3. In each repo the old `devloop-install` touched, delete the `pre-push` shim it wrote
   (`.git/hooks/pre-push`, when it names `devloop`).
4. Remove the `pr_gate` hook entry from `~/.claude/settings.json`, and the old commands
   (`devloop-*`) from the bin folder.
5. Remove each repo's own push gate, where it has one. In Decoy, the engine and platform
   repos block every `git push` and `gh pr create` until a local receipt exists
   (`.claude/hooks/decoy-quality-gate.sh`, registered in `.claude/settings.json`, and
   described in `AGENTS.md`). The new loop needs runners to push ticket branches and the
   draft pull request to open early, so that hook, its `decoy-gate-pass.sh` and the
   `AGENTS.md` paragraph go, in a pull request of their own.
6. Point the rules at one place. The plugin no longer ships a copy of the rulebooks;
   `rules_dir` in the project config names the one checkout.
7. Keep `~/.local/state/devloop/` until the first rows have shipped under the new loop,
   then archive it. Nothing reads it any more.
