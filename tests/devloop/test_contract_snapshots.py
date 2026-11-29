"""The surfaces the design freezes (section 3.5). A slice may add to them, never change them.

The expected values were captured from main at dc1e0b3, before the invariants slice.
Set REGEN_CONTRACTS=1 to rewrite the file after a change the owner approved.
"""

import json
import os
from pathlib import Path

from devloop import runs, slices, state_cli, status, store

FIXTURE = Path(__file__).parent / "fixtures" / "contracts.json"


def _help_texts(monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    parser = state_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "cmd")
    return {name: p.format_help() for name, p in sorted(sub.choices.items())}


def current(proj, monkeypatch):
    helps = _help_texts(monkeypatch)
    s = slices.new_slice(proj, "ROW", "S1", repo="main", risk="R1")
    slices.set_fields(proj, s["key"], rulebooks=["00-universal"])
    slices.move(proj, s["key"], "PLAN", "plan approved")
    event = [
        json.loads(line)
        for line in (store.state_dir(proj) / "events.jsonl").read_text().splitlines()
    ]
    moved = next(e for e in event if e["kind"] == "slice-moved")
    headings = [
        line
        for line in status.render_status(proj).splitlines()
        if line.startswith("## ")
    ]
    return {
        "subcommand_help": helps,
        "event_keys": sorted(moved),
        "slice_fields": {k: type(v).__name__ for k, v in sorted(s.items())},
        "status_headings": headings,
        "run_kinds": repr(sorted(runs.KINDS.items())),
        "run_kind_phases": repr(sorted(runs.KIND_PHASES.items())),
    }


def test_contract_snapshots(proj, monkeypatch):
    now = current(proj, monkeypatch)
    if os.environ.get("REGEN_CONTRACTS"):
        FIXTURE.parent.mkdir(exist_ok=True)
        FIXTURE.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n")
    want = json.loads(FIXTURE.read_text())
    for name, text in want["subcommand_help"].items():
        assert now["subcommand_help"].get(name) == text, name
    assert now["event_keys"] == want["event_keys"]
    assert now["slice_fields"] == want["slice_fields"]
    # New sections go after the existing ones.
    assert (
        now["status_headings"][: len(want["status_headings"])]
        == want["status_headings"]
    )
    assert now["run_kinds"] == want["run_kinds"]
    assert now["run_kind_phases"] == want["run_kind_phases"]


def test_every_old_subcommand_is_still_there(proj, monkeypatch):
    want = json.loads(FIXTURE.read_text())["subcommand_help"]
    assert set(want) <= set(_help_texts(monkeypatch))
