Status: current

# Code map

## Where things go

| Directory | What goes in it |
|---|---|
| `skills/dev-loop/` | The procedure and its briefs. Prose only. One fact lives in one file; the others point to it. |
| `agents/` | Subagent definitions. |
| `hooks/` | Claude Code hooks, one module per hook, registered in `hooks/hooks.json`. A hook decides; it holds no merge rule of its own. |
| `devloop/` | The plugin's Python. `receipts.py` owns receipts and the one merge decision (`check_pr`). `carry.py` owns the git questions for carrying receipts over a base merge. |
| `bin/` | Thin command wrappers over `devloop/`. |
| `tests/` | One test module per source module. `gitfix.py` builds a real git repo for tests that ask git questions. |
| `docs/specs/` | Design records. |
| `docs/archive/` | Plans and specs of removed features. |

## Rules of the code

- The plugin stores nothing. Anything that looks like state is read from GitHub or git.
- `receipts.check_pr` is the only place that decides whether a pull request may merge.
  The hook and `loop-receipt check` both call it.
- A new merge rule needs a test in `tests/test_loop_guard.py` that fails without it.
