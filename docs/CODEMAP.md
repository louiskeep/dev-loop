Status: current

# Code map

## Where things go

| Directory | What goes in it |
|---|---|
| `devloop/` | The state owners and commands: slices, runs, notes, merge, board, tick, `check.py`, `state_cli.py`. This directory is over the fan-out limit. Add no new top-level module; add a sub-package. |
| `devloop/state/` | State rules, storage, run records and invariants. Rule modules (`phases.py`, `invariants.py`) import nothing from `devloop` except `devloop.scrub` and each other. `probes.py` does the git, gh and file reads for the invariants. Nothing in this package imports `slices`, `runs`, `notes`, `merge`, `board`, `tick` or `state_cli`. |
| `devloop/dash/` | The dashboard: view, render, server, lifecycle. |
| `tests/` | Hook tests (`tests/test_*.py`). |
| `tests/devloop/` | Tests for `devloop/`. They mirror the package: `test_invariants.py` for `state/invariants.py`, and so on. Fixtures sit in `tests/devloop/fixtures/`, fake tools in `tests/devloop/fakebin/`. |
| `docs/plans/` | Plans and designs. |
| `docs/specs/` | Specs. |

## Invariants

`check.run_invariants` is the one entry point. The tick (`tick._pass`) and
`devloop-state PROJECT invariants` both call it. It builds a `probes.Sources` from the
existing owners, `probes.build_snapshot` reads git, gh, run directories and the event
journal, `invariants.run` runs the checks, and `invariants.record` writes the `inv:`
problems. Stamps, caches and the event offset live in `invariants-state.json`.

To add an invariant, add one `Inv` entry to `INVARIANTS` and a `test_inv_<name>_fires`
test. `test_every_invariant_has_a_firing_test` fails without the test.
