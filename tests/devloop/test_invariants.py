"""Pure checks over hand-built snapshots. No file, git or gh access here."""

import ast
import datetime
import re
from pathlib import Path

import pytest

from devloop.slices import TRANSITIONS
from devloop.state import invariants as inv
from devloop.state import phases
from devloop.state.invariants import UNCHECKED, Snapshot

NOW = datetime.datetime(2026, 11, 28, 12, 0, tzinfo=datetime.UTC)
HEAD = "a" * 40


def ago(**delta):
    return (NOW - datetime.timedelta(**delta)).isoformat()


def sl(key, phase, **kw):
    row, _, slice_id = key.partition("--")
    s = {
        "key": key,
        "row": row,
        "slice": slice_id,
        "repo": "engine",
        "phase": phase,
        "pr": None,
        "branch": None,
        "head": None,
        "waiting_on": None,
        "next_action": None,
        "run": None,
        "park_reason": None,
        "hold_question": None,
        "hold_release_option": "approve",
        "owner_answered": False,
        "last_moved_at": ago(hours=1),
        "evidence": {},
    }
    s.update(kw)
    return s


def snap(*slices, **kw):
    kw.setdefault("transitions", TRANSITIONS)
    return Snapshot(now=NOW, slices=list(slices), **kw)


def run_check(name, snapshot):
    entry = next(e for e in inv.INVARIANTS if e.name == name)
    return sorted(entry.check(snapshot))


def pr(
    state="OPEN", head=HEAD, merge="CLEAN", checks=(), merged_at=None, complete=True
):
    return {
        "state": state,
        "merged_at": merged_at,
        "head": head,
        "merge_state": merge,
        "checks": [{"name": n, "state": st, "required": req} for n, st, req in checks],
        "complete": complete,
    }


def q(answered=False, accepted=None):
    return {"answered": answered, "accepted": accepted}


# --- I1 -------------------------------------------------------------------------


def test_inv_plan_in_build_phase_fires():
    s = snap(sl("X--plan", "VERIFY"), sl("X--S1", "VERIFY"), sl("Y--plan", "REVIEW"))
    assert run_check("plan-in-build-phase", s) == [("X--plan", "fail")]


def test_kind_for_key_reads_the_slice_id():
    assert phases.kind_for_key("RUN-STREAM--plan") == "plan"
    assert phases.kind_for_key("58--G7-2-plan") == "plan"
    assert phases.kind_for_key("X--S1") == "build"
    assert phases.kind_for_key("PLAN--S1") == "build"


# --- I2 -------------------------------------------------------------------------

SHIPPED = "- engine #815 did a thing\n- CLI #415 other thing\n"
NAME = "document-without-shipped-entry"


def doc_slice(key="C--evidence", phase="DOCUMENT", pr_no=817, **kw):
    return sl(key, phase, pr=pr_no, **kw)


def test_inv_document_without_shipped_entry_fires():
    s = snap(
        doc_slice(),
        shipped=SHIPPED,
        prs={("engine", 817): pr("MERGED", merged_at=ago(hours=3))},
    )
    assert run_check(NAME, s) == [("C--evidence", "fail")]


def test_inv_document_with_shipped_entry_passes():
    s = snap(
        doc_slice(pr_no=815),
        doc_slice("D--x", "DONE", 415, repo="cli"),
        shipped=SHIPPED,
        prs={
            ("engine", 815): pr("MERGED", merged_at=ago(hours=3)),
            ("cli", 415): pr("MERGED", merged_at=ago(hours=3)),
        },
    )
    assert run_check(NAME, s) == []


def test_shipped_label_is_word_bounded():
    s = snap(
        doc_slice(pr_no=81),
        shipped="- engine #815 and xengine #81\n",
        prs={("engine", 81): pr("MERGED", merged_at=ago(hours=3))},
    )
    assert run_check(NAME, s) == [("C--evidence", "fail")]


def test_merge_window_uses_merged_at_and_ledger_at():
    young = snap(
        doc_slice(),
        shipped="",
        prs={("engine", 817): pr("MERGED", merged_at=ago(minutes=30))},
    )
    assert run_check(NAME, young) == []
    old = {"o/r#817@h": {"key": "C--evidence", "pr": 817, "at": ago(hours=3)}}
    proven = snap(doc_slice(), shipped="", merges=old, prs={("engine", 817): UNCHECKED})
    assert run_check(NAME, proven) == [("C--evidence", "fail")]
    new = {"o/r#817@h": {"key": "C--evidence", "pr": 817, "at": ago(minutes=5)}}
    fresh = snap(doc_slice(), shipped="", merges=new, prs={("engine", 817): UNCHECKED})
    assert run_check(NAME, fresh) == [("C--evidence", "unchecked")]


def test_open_pr_without_ledger_reads_unchecked_not_fail():
    s = snap(doc_slice(), shipped="", prs={("engine", 817): pr("OPEN")})
    assert run_check(NAME, s) == [("C--evidence", "unchecked")]


def test_shipped_fetch_failure_reads_unchecked_and_missing_config_runs_nothing():
    prs = {("engine", 817): pr("MERGED", merged_at=ago(hours=3))}
    failed = snap(doc_slice(), shipped=UNCHECKED, prs=prs)
    assert run_check(NAME, failed) == [("C--evidence", "unchecked")]
    none = snap(doc_slice(), shipped=None, prs=prs)
    assert run_check(NAME, none) == []


# --- I4 -------------------------------------------------------------------------

NONFK = "ENGINE-PIN--0.28.4 (owner question: merge #408 now or after engine #791)"
WAIT = "waiting-on-answered-question"


def test_inv_waiting_on_answered_question_fires():
    s = snap(
        sl("N--docs", "PARKED", waiting_on=NONFK),
        questions={"ENGINE-PIN--0.28.4": q(True, "wait-for-fix")},
    )
    assert run_check(WAIT, s) == [("N--docs", "fail")]
    open_q = snap(
        sl("N--docs", "PARKED", waiting_on=NONFK),
        questions={"ENGINE-PIN--0.28.4": q(False)},
    )
    assert run_check(WAIT, open_q) == []


def test_waiting_on_names_one_full_key_not_its_sibling():
    s = snap(
        sl("N--docs", "PARKED", waiting_on="owner question ENGINE-PIN--0.28.5."),
        questions={
            "ENGINE-PIN--0.28.4": q(True, "x"),
            "ENGINE-PIN--0.28.5": q(False),
        },
    )
    assert run_check(WAIT, s) == []


def test_lowercase_key_and_shorthand_rules():
    s = snap(
        sl("N--docs", "PARKED", waiting_on="owner question pin--x"),
        questions={"pin--x": q(True, "go")},
    )
    assert run_check(WAIT, s) == [("N--docs", "fail")]
    one = snap(
        sl("N--docs", "PARKED", waiting_on="owner question ENGINE-PIN"),
        questions={"ENGINE-PIN--a": q(True, "go")},
    )
    assert run_check(WAIT, one) == [("N--docs", "fail")]
    two = snap(
        sl("N--docs", "PARKED", waiting_on="owner question ENGINE-PIN"),
        questions={"ENGINE-PIN--a": q(True, "go"), "ENGINE-PIN--b": q(True, "go")},
    )
    assert run_check(WAIT, two) == []


def test_waiting_without_owner_words_is_not_read_and_page_missing_is_unchecked():
    s = snap(
        sl("N--docs", "PARKED", waiting_on="ENGINE-PIN--a"),
        questions={"ENGINE-PIN--a": q(True, "x")},
    )
    assert run_check(WAIT, s) == []
    gone = snap(
        sl("N--docs", "PARKED", waiting_on="owner ENGINE-PIN--a"), questions=None
    )
    assert run_check(WAIT, gone) == [("*", "unchecked")]


# --- I5 -------------------------------------------------------------------------


def test_inv_gate_branch_lacks_main_fires():
    gate = sl("D--S1b", "GATE", branch="feat/x")
    behind = snap(gate, ancestors={("engine", "feat/x"): False})
    assert run_check("gate-branch-lacks-main", behind) == [("D--S1b", "fail")]
    merged = snap(gate, ancestors={("engine", "feat/x"): True})
    assert run_check("gate-branch-lacks-main", merged) == []
    unknown = snap(gate, ancestors={("engine", "feat/x"): UNCHECKED})
    assert run_check("gate-branch-lacks-main", unknown) == [("D--S1b", "unchecked")]


def test_gate_branch_check_includes_review_with_go_only():
    ev = {HEAD: {"code:codex": {"verdict": "GO", "run": None, "at": ago(hours=2)}}}
    bad = {HEAD: {"code:codex": {"verdict": "NO-GO", "run": None, "at": ago(hours=2)}}}
    anc = {("engine", "feat/x"): False}
    go = sl("A--S1", "REVIEW", branch="feat/x", head=HEAD, evidence=ev)
    no = sl("B--S1", "REVIEW", branch="feat/x", head=HEAD, evidence=bad)
    assert run_check("gate-branch-lacks-main", snap(go, no, ancestors=anc)) == [
        ("A--S1", "fail")
    ]


# --- I6, I7 ---------------------------------------------------------------------


def test_inv_pr_state_mismatch_fires():
    s = snap(
        sl("G--S1", "GATE", pr=1),
        sl("D--S1", "DONE", pr=2),
        sl("K--S1", "GATE", pr=3),
        sl("M--S1", "DOCUMENT", pr=4),
        prs={
            ("engine", 1): pr("MERGED"),
            ("engine", 2): pr("OPEN"),
            ("engine", 3): pr("OPEN"),
            ("engine", 4): pr("MERGED"),
        },
    )
    assert run_check("pr-state-mismatch", s) == [("D--S1", "fail"), ("G--S1", "fail")]


def test_github_unavailable_reads_unchecked_for_gh_checks():
    s = snap(sl("G--S1", "GATE", pr=1), github=False)
    for name in ("pr-state-mismatch", "head-mismatch", "required-check-red"):
        assert run_check(name, s) == [("*", "unchecked")]
    one = snap(sl("G--S1", "GATE", pr=1), prs={("engine", 1): UNCHECKED})
    assert run_check("pr-state-mismatch", one) == [("G--S1", "unchecked")]


def test_inv_head_mismatch_fires():
    s = snap(
        sl("A--S1", "VERIFY", pr=1, head="b" * 40),
        sl("B--S1", "VERIFY", pr=2, head="aaaaaaa"),
        sl("C--S1", "VERIFY", pr=3, head=None),
        prs={("engine", n): pr(head=HEAD) for n in (1, 2, 3)},
    )
    # a slice with no recorded head cannot be compared: unchecked, not pass
    assert run_check("head-mismatch", s) == [("A--S1", "fail"), ("C--S1", "unchecked")]


# --- I14 ------------------------------------------------------------------------


def i14(checks, merge="UNSTABLE", required=(), complete=True, phase="GATE"):
    s = snap(
        sl("V--S1", phase, pr=9),
        prs={("engine", 9): pr(merge=merge, checks=checks, complete=complete)},
        required={"engine": frozenset(required)},
    )
    return run_check("required-check-red", s)


def test_inv_required_check_red_fires():
    fail = [("V--S1", "fail")]
    # GitHub says the red check is required, with and without BLOCKED.
    assert i14([("compat-preflight", "FAILURE", True)], merge="CLEAN") == fail
    assert i14([("compat-preflight", "FAILURE", True)], merge="BLOCKED") == fail
    # A configured name is required even when GitHub does not say so.
    cfg = ["engine-gate/verdict"]
    assert i14([("engine-gate/verdict", "FAILURE", False)], required=cfg) == fail
    assert i14([("engine-gate/verdict", "ERROR", None)], required=cfg) == fail
    # An unlisted red check fires when the merge state is BLOCKED.
    assert i14([("lint", "TIMED_OUT", False)], merge="BLOCKED") == fail
    for state in ("CANCELLED", "ACTION_REQUIRED"):
        assert i14([("x", state, True)]) == fail
    assert i14([("x", "FAILURE", True)], phase="VERIFY") == fail
    assert i14([("x", "FAILURE", True)], phase="REVIEW") == fail


def test_inv_required_check_red_ignores_optional():
    assert i14([("lint", "FAILURE", False)], merge="UNSTABLE") == []
    assert i14([("lint", "SUCCESS", True)], merge="BLOCKED") == []
    assert i14([("lint", "FAILURE", True)], phase="DEVELOP") == []
    assert i14([("lint", "FAILURE", True)], phase="DOCUMENT") == []


def test_required_check_unknown_or_incomplete_reads_unchecked():
    # The per-PR CLI rollup cannot prove an unlisted red check optional.
    assert i14([("lint", "FAILURE", None)]) == [("V--S1", "unchecked")]
    # A missing page of contexts: no known failure, so nothing is proven.
    assert i14([("lint", "SUCCESS", True)], complete=False) == [("V--S1", "unchecked")]
    # A known failure still fires when pages are missing.
    assert i14([("lint", "FAILURE", True)], complete=False) == [("V--S1", "fail")]


# --- I10 ------------------------------------------------------------------------


def mv(key, frm, to):
    return {"kind": "slice-moved", "key": key, "from": frm, "to": to}


def test_inv_illegal_move_fires():
    bad = [mv("A--S1", "VERIFY", "GATE")]
    head = snap(moves=bad, prev_mode="headless", mode="headless")
    assert run_check("illegal-move", head) == [("A--S1", "fail")]
    live = snap(moves=bad, prev_mode="live", mode="live")
    assert run_check("illegal-move", live) == []
    plan = [mv("B--plan", "PLAN", "DEVELOP")]
    for mode in ("headless", "live"):
        s = snap(moves=plan, prev_mode=mode, mode=mode)
        assert run_check("illegal-move", s) == [("B--plan", "fail")]


def test_move_read_across_a_mode_switch_is_unchecked_not_fail():
    s = snap(moves=[mv("A--S1", "VERIFY", "GATE")], prev_mode="live", mode="headless")
    assert run_check("illegal-move", s) == [("A--S1", "unchecked")]
    both = [mv("A--S1", "DOCUMENT", "FRAME")]
    s = snap(moves=both, prev_mode="live", mode="headless")
    assert run_check("illegal-move", s) == [("A--S1", "fail")]
    plan = [mv("B--plan", "PLAN", "DEVELOP")]
    s = snap(moves=plan, prev_mode="live", mode="headless")
    assert run_check("illegal-move", s) == [("B--plan", "fail")]


def test_legal_moves_pass_and_no_events_means_nothing():
    ok = [mv("A--S1", "VERIFY", "REVIEW"), mv("B--plan", "PLAN", "REVIEW")]
    s = snap(moves=ok, prev_mode="live", mode="live")
    assert run_check("illegal-move", s) == []
    assert run_check("illegal-move", snap()) == []


def test_live_moves_follow_the_design_table():
    build = phases.live_moves(TRANSITIONS, "build")
    plan = phases.live_moves(TRANSITIONS, "plan")
    assert "GATE" in build["VERIFY"] and "REVIEW" in build["REMEDIATE"]
    assert "DEVELOP" in build["FRAME"] and "REVIEW" not in build["PLAN"]
    assert "REVIEW" in plan["PLAN"] and "DONE" in plan["REVIEW"]
    for bad in phases.PLAN_BAD_PHASES:
        assert all(bad not in dest for dest in plan.values())
        assert {"PLAN", "REVIEW", "DONE", "PARKED"} <= plan[bad]
    assert "DOCUMENT" not in build["DOCUMENT"]
    assert "GATE" not in TRANSITIONS["VERIFY"]  # the headless table is not edited


def test_phase_constants_match_slices():
    from devloop import slices

    assert phases.ACTIVE_PHASES == slices.ACTIVE
    assert phases.OWNER_PARKS == slices.OWNER_PARKS


# --- I11 ------------------------------------------------------------------------


def held(key="H--S1", **kw):
    kw.setdefault("hold_question", "hold:" + key)
    return sl(key, "HELD", **kw)


def parked(key="P--S1", **kw):
    kw.setdefault("hold_question", "hold:" + key)
    return sl(key, "PARKED", park_reason="failed-twice", **kw)


def test_inv_held_without_question_fires():
    no_q = snap(held(hold_question=None), questions={})
    assert run_check("held-without-question", no_q) == [("H--S1", "fail")]
    missing = snap(held(), questions={})
    assert run_check("held-without-question", missing) == [("H--S1", "fail")]
    unapplied = snap(
        held(), questions={"hold:H--S1": q(True, "approve")}, lifts={"H--S1": True}
    )
    assert run_check("held-without-question", unapplied) == [("H--S1", "fail")]
    stuck = snap(
        parked(), questions={"hold:P--S1": q(True, "approve")}, lifts={"P--S1": True}
    )
    assert run_check("held-without-question", stuck) == [("P--S1", "fail")]


def test_held_with_open_or_keep_held_question_passes():
    open_q = snap(held(), questions={"hold:H--S1": q(False)})
    assert run_check("held-without-question", open_q) == []
    keep = snap(
        held(), questions={"hold:H--S1": q(True, "keep-held")}, lifts={"H--S1": False}
    )
    assert run_check("held-without-question", keep) == []
    assert (
        run_check(
            "held-without-question", snap(parked(), questions={"hold:P--S1": q()})
        )
        == []
    )
    applied = snap(
        parked(owner_answered=True),
        questions={"hold:P--S1": q(True, "approve")},
        lifts={"P--S1": True},
    )
    assert run_check("held-without-question", applied) == []
    other = sl("O--S1", "PARKED", park_reason="blocked-on-ci")
    assert run_check("held-without-question", snap(other, questions={})) == []


def test_held_with_page_missing_is_unchecked_but_empty_question_still_fails():
    s = snap(held(), questions=None)
    assert run_check("held-without-question", s) == [("*", "unchecked")]
    both = snap(held(hold_question=None), held("G--S1"), questions=None)
    assert run_check("held-without-question", both) == [
        ("*", "unchecked"),
        ("H--S1", "fail"),
    ]
    alone = snap(held(hold_question=None), questions=None)
    assert run_check("held-without-question", alone) == [("H--S1", "fail")]


# --- I12 ------------------------------------------------------------------------


def test_inv_stale_slice_fires():
    old = sl("S--S1", "VERIFY", last_moved_at=ago(hours=13))
    assert run_check("stale-slice", snap(old)) == [("S--S1", "fail")]
    young = sl("S--S1", "VERIFY", last_moved_at=ago(hours=11))
    assert run_check("stale-slice", snap(young)) == []
    waiting = sl("S--S1", "VERIFY", last_moved_at=ago(hours=13), waiting_on="owner")
    assert run_check("stale-slice", snap(waiting)) == []
    done = sl("S--S1", "DONE", last_moved_at=ago(hours=30))
    assert run_check("stale-slice", snap(done)) == []


def test_run_activity_keeps_a_slice_fresh():
    old = sl("S--S1", "VERIFY", last_moved_at=ago(hours=13))
    hour = (NOW - datetime.timedelta(hours=1)).timestamp()
    active = {
        "id": "r1",
        "key": "S--S1",
        "exited": False,
        "closed": False,
        "active": hour,
    }
    assert run_check("stale-slice", snap(old, runs=[active])) == []
    quiet = {**active, "active": (NOW - datetime.timedelta(hours=14)).timestamp()}
    assert run_check("stale-slice", snap(old, runs=[quiet])) == [("S--S1", "fail")]
    other = {**active, "key": "Z--S1"}
    assert run_check("stale-slice", snap(old, runs=[other])) == [("S--S1", "fail")]


# --- I15 ------------------------------------------------------------------------


def run_rec(rid, key, exited=True, closed=False, active=None):
    return {"id": rid, "key": key, "exited": exited, "closed": closed, "active": active}


def test_inv_orphaned_headless_run_fires():
    runs = [
        run_rec("r1", "A--S1"),
        run_rec("r2", "B--S1", closed=True),
        run_rec("r3", "C--S1", exited=False),
    ]
    s = snap(sl("A--S1", "VERIFY", run="r1"), mode="live", runs=runs)
    assert run_check("orphaned-headless-run", s) == [("A--S1", "fail"), ("r1", "fail")]
    headless = snap(sl("A--S1", "VERIFY", run="r1"), mode="headless", runs=runs)
    assert run_check("orphaned-headless-run", headless) == []


# --- I16 ------------------------------------------------------------------------


def test_inv_pr_shared_fires():
    a, b = sl("C--plan", "VERIFY", pr=828), sl("C--E5", "GATE", pr=828)
    assert run_check("pr-shared", snap(a, b)) == [("engine-828", "fail")]
    done = sl("C--E5", "DONE", pr=828)
    assert run_check("pr-shared", snap(a, done)) == []
    other = sl("C--E5", "GATE", pr=828, repo="cli")
    assert run_check("pr-shared", snap(a, other)) == []
    parked_slice = sl("C--E5", "PARKED", pr=828)
    assert run_check("pr-shared", snap(a, parked_slice)) == []


# --- runner and guards ----------------------------------------------------------


def test_every_invariant_has_a_firing_test():
    source = Path(__file__).read_text()
    for entry in inv.INVARIANTS:
        want = "test_inv_" + entry.name.replace("-", "_") + "_fires"
        assert re.search(rf"^def {want}\(", source, re.MULTILINE), want


def test_invariant_names_are_the_s1_set():
    assert {e.name for e in inv.INVARIANTS} == {
        "plan-in-build-phase",
        "document-without-shipped-entry",
        "waiting-on-answered-question",
        "gate-branch-lacks-main",
        "pr-state-mismatch",
        "head-mismatch",
        "illegal-move",
        "held-without-question",
        "stale-slice",
        "required-check-red",
        "orphaned-headless-run",
        "pr-shared",
    }


def test_run_collects_fail_and_unchecked_and_survives_a_raise(monkeypatch):
    def boom(_):
        raise RuntimeError("secret text here")

    entry = inv.INVARIANTS[0]
    monkeypatch.setattr(
        inv, "INVARIANTS", (entry._replace(check=boom), *inv.INVARIANTS[1:])
    )
    s = snap(
        sl("X--plan", "VERIFY"),
        sl("Y--S1", "GATE", pr=1),
        prs={("engine", 1): UNCHECKED},
    )
    out = inv.run(s)
    assert out[entry.name] is inv.ERROR
    assert out["pr-state-mismatch"].unchecked == {"Y--S1"}
    lines = inv.render_lines(out)
    assert f"FAIL invariant-error {entry.name}" in lines
    assert "UNCHECKED pr-state-mismatch" in lines
    assert all("secret" not in line for line in lines)


def _imports(path):
    """Every `devloop...` module a file imports, relative imports resolved."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level == 1:
                base = "devloop.state" + ("." + base if base else "")
            elif node.level == 2:
                base = "devloop" + ("." + base if base else "")
            if node.module and base != "devloop":
                found.add(base)
            else:
                found.update(f"{base}.{a.name}" for a in node.names)
    return {m for m in found if m.startswith("devloop")}


def test_state_modules_import_only_what_the_design_allows():
    root = Path(__file__).resolve().parents[2] / "devloop" / "state"
    own = {"devloop.state.phases", "devloop.state.invariants"}
    allowed = {
        "phases.py": {"devloop.scrub"},
        "invariants.py": {"devloop.scrub"} | own,
        "probes.py": {
            "devloop.store",
            "devloop.project",
            "devloop.scrub",
            "devloop.state",
        }
        | own,
    }
    for fname, ok in allowed.items():
        assert _imports(root / fname) <= ok, fname
    for path in root.glob("*.py"):
        for mod in _imports(path):
            tail = mod.split(".")[1]
            assert tail not in {
                "slices",
                "runs",
                "notes",
                "merge",
                "board",
                "tick",
                "state_cli",
            }


@pytest.mark.parametrize("entry", inv.INVARIANTS, ids=lambda e: e.name)
def test_each_invariant_has_text_for_its_problem(entry):
    assert entry.impact and entry.fix


# --- Codex round 1 --------------------------------------------------------------


def test_live_plan_slice_in_a_bad_phase_leaves_only_by_the_listed_exits():
    table = phases.live_moves(TRANSITIONS, "plan")
    for frm in phases.PLAN_BAD_PHASES:
        assert table[frm] == set(phases.PLAN_EXITS)
    s = snap(
        mode="live", moves=[{"key": "X--plan", "from": "VERIFY", "to": "REMEDIATE"}]
    )
    s.prev_mode = "live"
    assert run_check("illegal-move", s) == [("X--plan", "fail")]


def test_unreadable_events_fail_i10_not_pass():
    s = snap(moves_unreadable=True)
    assert run_check("illegal-move", s) == [("events-unreadable", "fail")]


def test_a_run_without_a_readable_request_is_still_an_orphan():
    runs = [{"id": "r1", "key": None, "exited": True, "closed": False, "active": None}]
    assert run_check("orphaned-headless-run", snap(mode="live", runs=runs)) == [
        ("r1", "fail")
    ]


def test_stale_slice_reads_unchecked_when_an_unattributed_run_is_fresh():
    old = sl("X--S1", "VERIFY", last_moved_at=ago(hours=20))
    fresh = {
        "id": "r1",
        "key": None,
        "exited": False,
        "closed": False,
        "active": NOW.timestamp() - 60,
    }
    assert run_check("stale-slice", snap(old, runs=[fresh])) == [("X--S1", "unchecked")]
    assert run_check("stale-slice", snap(old)) == [("X--S1", "fail")]


def test_an_old_done_slice_is_still_checked():
    old = doc_slice("D--x", "DONE", 815, last_moved_at=ago(days=30))
    s = snap(old, shipped="", prs={("engine", 815): pr("OPEN", head=HEAD)})
    assert run_check("pr-state-mismatch", s) == [("D--x", "fail")]
    merged = snap(
        old,
        shipped="",
        prs={("engine", 815): pr("MERGED", merged_at=ago(days=30))},
    )
    assert run_check(NAME, merged) == [("D--x", "fail")]


def test_open_pr_with_no_slice_head_reads_unchecked():
    s = snap(sl("X--S1", "GATE", pr=5), prs={("engine", 5): pr("OPEN")})
    assert run_check("head-mismatch", s) == [("X--S1", "unchecked")]


def test_unreadable_slices_make_every_result_unchecked_for_them():
    s = snap(sl("X--S1", "GATE", pr=5), unreadable=["Y--S1"])
    out = inv.run(s)
    for res in out.values():
        assert "Y--S1" in res.unchecked
    assert out["pr-shared"].whole
