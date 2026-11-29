"""The probes (git, gh, files), the recording step, the command and the tick hook."""

import datetime
import json
import os
import time
from pathlib import Path

import gitfix
import pytest

from devloop import board, check, notes, slices, state_cli, status, store, tick
from devloop.state import invariants as inv
from devloop.state import probes

HEAD = "a" * 40
T0 = datetime.datetime(2026, 11, 28, 12, 0, tzinfo=datetime.UTC)


def later(minutes):
    return T0 + datetime.timedelta(minutes=minutes)


@pytest.fixture(autouse=True)
def env(proj, fakebin, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "gh.log"))
    monkeypatch.setenv("FAKE_GH_JSON", str(tmp_path / "gh.json"))
    monkeypatch.setenv("FAKE_NOTIFY_LOG", str(tmp_path / "notify.log"))


@pytest.fixture
def gh(tmp_path):
    path = tmp_path / "gh.json"

    def write(**doc):
        path.write_text(json.dumps(doc))

    write()
    return write


@pytest.fixture
def gh_calls(tmp_path):
    def calls():
        p = tmp_path / "gh.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    return calls


def gql(state="OPEN", head=HEAD, merge="CLEAN", checks=(), more=None, merged_at=None):
    """A pull request node in the GraphQL shape the probe asks for."""
    nodes = []
    for typename, name, st, required in checks:
        if typename == "CheckRun":
            nodes.append(
                {
                    "__typename": typename,
                    "name": name,
                    "conclusion": st,
                    "status": "COMPLETED",
                    "isRequired": required,
                }
            )
        else:
            nodes.append(
                {
                    "__typename": typename,
                    "context": name,
                    "state": st,
                    "isRequired": required,
                }
            )
    page = {"hasNextPage": bool(more), "endCursor": more}
    return {
        "state": state,
        "mergedAt": merged_at,
        "headRefOid": head,
        "mergeStateStatus": merge,
        "commits": {
            "nodes": [
                {
                    "commit": {
                        "oid": head,
                        "statusCheckRollup": {
                            "contexts": {"pageInfo": page, "nodes": nodes}
                        },
                    }
                }
            ]
        },
    }


def scan(proj, **kw):
    kw.setdefault("now", T0)
    return check.run_invariants(proj, **kw)


def lines(proj, **kw):
    return scan(proj, **kw).lines


def open_problems(proj):
    data = store.read_json(store.state_dir(proj) / "problems.json").get("problems", {})
    return {k for k, v in data.items() if v["open"]}


def state_file(proj):
    return store.read_json(store.state_dir(proj) / "invariants-state.json")


def real_repo(proj, cfg_edit, tmp_path):
    fix = gitfix.Fix(tmp_path / "fix")
    cfg_edit(lambda c: c["repos"][0].update(path=str(fix.path)))
    return fix


# --- git probes -----------------------------------------------------------------


def test_inv_gate_branch_lacks_main_from_real_git(proj, cfg_edit, mk_slice, tmp_path):
    fix = real_repo(proj, cfg_edit, tmp_path)
    fix.branch("feat/x")
    fix.write("f.txt", "1")
    fix.commit("work")
    gitfix.git(fix.path, "push", "-q", "origin", "feat/x")
    fix.advance_main("m.txt")
    key = mk_slice(proj, "GATE", branch="feat/x")
    assert f"FAIL gate-branch-lacks-main {key}" in lines(proj, github=False)
    fix.checkout("feat/x")
    fix.merge_main()
    gitfix.git(fix.path, "push", "-q", "origin", "feat/x")
    out = lines(proj, github=False, now=later(10))
    assert not any("gate-branch-lacks-main" in x for x in out)
    assert "inv:gate-branch-lacks-main:" + key not in open_problems(proj)


def test_fetch_failure_reads_unchecked(proj, mk_slice):
    mk_slice(proj, "GATE", branch="feat/x")
    out = lines(proj, github=False)
    assert "UNCHECKED gate-branch-lacks-main" in out
    assert not any(x.startswith("FAIL gate-branch") for x in out)


def test_missing_branch_ref_after_a_good_fetch_reads_unchecked(
    proj, cfg_edit, mk_slice, tmp_path
):
    real_repo(proj, cfg_edit, tmp_path)
    mk_slice(proj, "GATE", branch="feat/never-pushed")
    assert "UNCHECKED gate-branch-lacks-main" in lines(proj, github=False)


def test_document_without_shipped_entry_reads_origin_main_not_the_working_tree(
    proj, cfg_edit, mk_slice, tmp_path
):
    fix = real_repo(proj, cfg_edit, tmp_path)
    doc = fix.path / "docs" / "RECENTLY-SHIPPED.md"
    fix.write("docs/RECENTLY-SHIPPED.md", "- main #1 old\n")
    fix.commit("shipped")
    gitfix.git(fix.path, "push", "-q", "origin", "main")
    cfg_edit(lambda c: c.update(shipped_doc=str(doc)))
    doc.write_text("- main #1 old\n- main #817 only in the working tree\n")
    key = mk_slice(proj, "DOCUMENT", pr=817)
    ident = {"slug": "own/main", "pr": 817, "head": "h1"}
    s = slices.load(proj, key)
    board.record_merge(proj, ident, s)
    first = board.merge_records(proj)["own/main#817@h1"]["at"]
    board.record_merge(proj, ident, s)  # a repeated `merged` adds nothing
    assert board.merge_records(proj)["own/main#817@h1"]["at"] == first
    path = store.state_dir(proj) / "merges.json"
    data = store.read_json(path)
    old = (T0 - datetime.timedelta(hours=3)).isoformat()
    data["merges"]["own/main#817@h1"]["at"] = old
    store.write_json(path, data)
    out = lines(proj, github=False)
    assert f"FAIL document-without-shipped-entry {key}" in out
    assert f"FAIL document-without-shipped-entry {key}" in lines(
        proj, github=False, now=later(6)
    )
    fix.write("docs/RECENTLY-SHIPPED.md", "- main #1 old\n- main #817 landed\n")
    fix.commit("shipped 817")
    gitfix.git(fix.path, "push", "-q", "origin", "main")
    again = lines(proj, github=False, now=later(20))
    assert not any("document-without-shipped-entry" in x for x in again)


# --- gh probes ------------------------------------------------------------------


def test_graphql_one_call_decides_i6_i7_i14(proj, mk_slice, gh, gh_calls):
    a = mk_slice(proj, "GATE", pr=809, head="b" * 40)
    b = mk_slice(proj, "VERIFY", pr=789)
    gh(
        graphql={
            "prs": {
                "809": gql(
                    checks=[("CheckRun", "compat-preflight", "FAILURE", True)],
                    merge="BLOCKED",
                    state="MERGED",
                ),
                "789": gql(
                    checks=[("StatusContext", "engine-gate/verdict", "FAILURE", True)]
                ),
            }
        }
    )
    out = lines(proj)
    assert f"FAIL pr-state-mismatch {a}" in out
    assert f"FAIL head-mismatch {a}" not in out  # a merged PR is not compared
    assert f"FAIL required-check-red {b}" in out
    graphql = [c for c in gh_calls() if c[:2] == ["api", "graphql"]]
    assert len(graphql) == 1
    assert not [c for c in gh_calls() if c[:2] == ["pr", "view"]]


def test_graphql_follows_the_cursor_on_the_same_head(proj, mk_slice, gh):
    key = mk_slice(proj, "GATE", pr=5, head=HEAD)
    page2 = {
        "oid": HEAD,
        "contexts": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [
                {
                    "__typename": "CheckRun",
                    "name": "late",
                    "conclusion": "FAILURE",
                    "status": "COMPLETED",
                    "isRequired": True,
                }
            ],
        },
    }
    gh(
        graphql={
            "prs": {"5": gql(more="c1", checks=[("CheckRun", "ok", "SUCCESS", True)])},
            "pages": {"5": {"c1": page2}},
        }
    )
    assert f"FAIL required-check-red {key}" in lines(proj)


def test_inv_required_check_red_with_gate_status_alone(proj, cfg_edit, mk_slice, gh):
    cfg_edit(
        lambda c: c.update(
            merge={
                "allowed": True,
                "repos": {"main": {"gate_status": "engine-gate/verdict"}},
            }
        )
    )
    key = mk_slice(proj, "GATE", pr=5, head=HEAD)
    gh(
        graphql={
            "prs": {
                "5": gql(
                    merge="UNSTABLE",
                    checks=[("StatusContext", "engine-gate/verdict", "FAILURE", False)],
                )
            }
        }
    )
    assert f"FAIL required-check-red {key}" in lines(proj)


def test_graphql_failure_falls_back_per_pr(proj, mk_slice, gh, gh_calls):
    a = mk_slice(proj, "GATE", pr=5, head=HEAD)
    b = mk_slice(proj, "GATE", pr=6, head=HEAD)
    gh(
        graphql={"fail": True},
        mergeStateStatus="BLOCKED",
        statusCheckRollup=[
            {"name": "x", "conclusion": "FAILURE", "status": "COMPLETED"}
        ],
        views={"6": {"state": "MERGED"}},
    )
    out = lines(proj)
    views = [c for c in gh_calls() if c[:2] == ["pr", "view"]]
    assert sorted(c[2] for c in views) == ["5", "6"]
    assert f"FAIL required-check-red {a}" in out  # BLOCKED with any red check
    assert f"FAIL pr-state-mismatch {b}" in out
    lines(proj, now=later(5))  # inside ten minutes: no second round of calls
    assert len([c for c in gh_calls() if c[:2] == ["pr", "view"]]) == 2


def test_github_failure_reads_unchecked_not_pass(proj, mk_slice, gh):
    key = mk_slice(proj, "GATE", pr=5, head=HEAD)
    notes.problem(proj, f"inv:pr-state-mismatch:{key}", impact="i", fix="f")
    gh(graphql={"fail": True}, fail_view=True)
    out = lines(proj)
    for name in ("pr-state-mismatch", "head-mismatch", "required-check-red"):
        assert f"UNCHECKED {name}" in out
    assert not any(x.startswith("FAIL") for x in out)
    assert f"inv:pr-state-mismatch:{key}" in open_problems(proj)


def test_no_github_flag_makes_gh_checks_unchecked_and_runs_no_gh(
    proj, mk_slice, gh_calls
):
    mk_slice(proj, "GATE", pr=5, head=HEAD)
    out = lines(proj, github=False)
    assert "UNCHECKED pr-state-mismatch" in out
    assert not gh_calls()


def test_mixed_fail_and_unchecked_in_one_check(proj, mk_slice, gh):
    red = mk_slice(proj, "GATE", pr=1, head=HEAD)
    unread = mk_slice(proj, "GATE", pr=2, head=HEAD)
    notes.problem(proj, f"inv:required-check-red:{unread}", impact="i", fix="f")
    gh(
        graphql={
            "prs": {
                "1": gql(checks=[("CheckRun", "c", "FAILURE", True)]),
                "2": gql(more="c9", checks=[("CheckRun", "c", "SUCCESS", True)]),
            }
        }
    )
    out = lines(proj)
    assert f"FAIL required-check-red {red}" in out
    assert "UNCHECKED required-check-red" in out
    assert open_problems(proj) >= {
        f"inv:required-check-red:{red}",
        f"inv:required-check-red:{unread}",
    }


# --- the files and the runner ---------------------------------------------------


def run_dir(proj, rid, key, *, exit_=True, markers=(), log_age=None):
    rd = store.run_dir(proj, rid)
    out = store.out_dir(rd)
    out.mkdir(parents=True)
    row, sid = key.split("--", 1)
    store.write_json(
        rd / "request.json",
        {"id": rid, "row": row, "slice": sid, "out": str(out / "last")},
    )
    if exit_:
        store.write_json(rd / "exit", {"code": 0, "reason": "exit"})
    for m in markers:
        (rd / m).write_text("")
    if log_age is not None:
        log = out / "log"
        log.write_text("x")
        when = time.time() - log_age
        os.utime(log, (when, when))
    return rd


def test_inv_orphaned_headless_run_from_run_dirs(proj, cfg_edit, mk_slice):
    key = mk_slice(proj, "VERIFY", run="r1", waiting_on="a worker")
    run_dir(proj, "r1", key)
    run_dir(proj, "r2", "Z--S1", markers=("rejected",))
    run_dir(proj, "r3", "Z--S2", markers=("discarded",))
    assert not any("orphaned" in x for x in lines(proj, github=False))
    cfg_edit(lambda c: c.update(mode="live"))
    out = lines(proj, github=False, now=later(1))
    assert "FAIL orphaned-headless-run r1" in out
    assert f"FAIL orphaned-headless-run {key}" in out
    assert not any(x.endswith(("r2", "r3")) for x in out)


def test_run_activity_uses_the_files_the_wrapper_watches(proj, mk_slice):
    key = mk_slice(proj, "VERIFY")
    path = slices.slice_path(proj, key)
    data = json.loads(path.read_text())
    data["last_moved_at"] = (
        datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=13)
    ).isoformat()
    path.write_text(json.dumps(data))
    now = datetime.datetime.now(datetime.UTC)
    assert f"FAIL stale-slice {key}" in lines(proj, github=False, now=now)
    rd = run_dir(proj, "r1", key, exit_=False, log_age=3600)
    os.utime(rd, (0, 0))  # a directory mtime proves nothing
    assert f"FAIL stale-slice {key}" not in lines(proj, github=False, now=now)


def test_check_exception_does_not_stop_others(proj, mk_slice, monkeypatch):
    a = mk_slice(proj, "GATE", pr=5)
    b = mk_slice(proj, "GATE", pr=5)
    notes.problem(proj, "inv:plan-in-build-phase:Z--plan", impact="i", fix="f")

    def boom(_):
        raise RuntimeError("secret")

    entry = inv.INVARIANTS[0]
    real = inv.INVARIANTS
    monkeypatch.setattr(inv, "INVARIANTS", (entry._replace(check=boom), *real[1:]))
    out = lines(proj, github=False)
    assert "FAIL invariant-error plan-in-build-phase" in out
    assert "FAIL pr-shared main-5" in out
    assert "inv:plan-in-build-phase:Z--plan" in open_problems(proj)
    assert "inv:invariant-error:plan-in-build-phase" in open_problems(proj)
    assert a != b
    monkeypatch.setattr(inv, "INVARIANTS", real)
    scan(proj, github=False, now=later(1))
    assert "inv:invariant-error:plan-in-build-phase" not in open_problems(proj)


def test_problem_closes_when_invariant_passes(proj, mk_slice):
    mk_slice(proj, "GATE", pr=5)
    key = mk_slice(proj, "GATE", pr=5)
    assert "FAIL pr-shared main-5" in lines(proj, github=False)
    assert "inv:pr-shared:main-5" in open_problems(proj)
    s = slices.load(proj, key)
    s["phase"] = "DONE"
    slices._save(proj, s)
    scan(proj, github=False, now=later(1))
    assert "inv:pr-shared:main-5" not in open_problems(proj)


def events_path(proj):
    return store.state_dir(proj) / "events.jsonl"


def move_event(proj, key, frm, to):
    store.append_event(
        proj, "slice-moved", key=key, row="R", slice="S", to=to, **{"from": frm}
    )


def test_inv_illegal_move_from_the_journal_and_it_stays_open(proj, mk_slice, cfg_edit):
    key = mk_slice(proj, "GATE")
    move_event(proj, key, "VERIFY", "GATE")  # before the first scan: never checked
    assert not any("illegal-move" in x for x in lines(proj, github=False))
    move_event(proj, key, "VERIFY", "GATE")
    assert f"FAIL illegal-move {key}" in lines(proj, github=False, now=later(1))
    assert f"inv:illegal-move:{key}" in open_problems(proj)
    out = lines(proj, github=False, now=later(2))  # a clean scan does not close it
    assert not any("illegal-move" in x for x in out)
    assert f"inv:illegal-move:{key}" in open_problems(proj)


def test_events_shorter_than_the_offset_reset_it(proj, mk_slice):
    key = mk_slice(proj, "GATE")
    move_event(proj, key, "VERIFY", "GATE")
    scan(proj, github=False)
    events_path(proj).write_text("")
    move_event(proj, key, "VERIFY", "GATE")
    out = lines(proj, github=False, now=later(1))
    assert not any("illegal-move" in x for x in out)
    assert state_file(proj)["offset"] == events_path(proj).stat().st_size


def test_record_failure_keeps_event_offset(proj, mk_slice, monkeypatch):
    key = mk_slice(proj, "GATE")
    scan(proj, github=False)
    offset = state_file(proj)["offset"]
    move_event(proj, key, "VERIFY", "GATE")
    alerts = []

    def alert(reason, text):
        alerts.append(reason)

    real = notes._render_problems
    monkeypatch.setattr(
        notes, "_render_problems", lambda *a: (_ for _ in ()).throw(OSError("disk"))
    )
    with pytest.raises(OSError):
        scan(proj, github=False, now=later(1), alert=alert, headless=True)
    monkeypatch.setattr(notes, "_render_problems", real)
    assert state_file(proj)["offset"] == offset
    out = scan(proj, github=False, now=later(2), alert=alert, headless=True)
    assert f"FAIL illegal-move {key}" in out.lines
    entry = store.read_json(store.state_dir(proj) / "problems.json")["problems"][
        f"inv:illegal-move:{key}"
    ]
    assert entry["count"] == 1
    assert len(alerts) == 1
    assert state_file(proj)["offset"] > offset


def test_i10_error_keeps_offset_and_mode(proj, mk_slice, monkeypatch):
    key = mk_slice(proj, "GATE")
    scan(proj, github=False)
    before = state_file(proj)
    move_event(proj, key, "VERIFY", "GATE")
    real = inv.INVARIANTS
    i = next(n for n, e in enumerate(real) if e.name == "illegal-move")

    def boom(_):
        raise RuntimeError("x")

    monkeypatch.setattr(
        inv, "INVARIANTS", (*real[:i], real[i]._replace(check=boom), *real[i + 1 :])
    )
    out = scan(proj, github=False, now=later(1))
    assert "FAIL invariant-error illegal-move" in out.lines
    assert state_file(proj)["offset"] == before["offset"]
    assert state_file(proj)["mode"] == before["mode"]
    monkeypatch.setattr(inv, "INVARIANTS", real)
    assert f"FAIL illegal-move {key}" in lines(proj, github=False, now=later(2))


def test_headless_alert_fires_for_a_problem_first_seen_in_this_scan(proj, mk_slice):
    mk_slice(proj, "GATE", pr=5)
    mk_slice(proj, "GATE", pr=5)
    alerts = []
    for minute in (0, 1):
        scan(
            proj,
            github=False,
            now=later(minute),
            alert=lambda r, t: alerts.append(r),
            headless=True,
        )
    assert alerts == ["inv-pr-shared-main-5"]


# --- the command ----------------------------------------------------------------


def test_invariants_cli_exit_codes(proj, mk_slice, capsys):
    assert state_cli.main([proj, "invariants", "--no-github"]) == 0
    assert capsys.readouterr().out.strip() == ""
    mk_slice(proj, "GATE", pr=5)
    key = mk_slice(proj, "GATE", pr=5)
    assert state_cli.main([proj, "invariants", "--no-github"]) == 3
    out = capsys.readouterr().out
    assert "FAIL pr-shared main-5" in out and "UNCHECKED pr-state-mismatch" in out
    assert state_cli.main([proj, "invariants", "--no-github", "--json"]) == 3
    rows = json.loads(capsys.readouterr().out)
    assert {"name": "pr-shared", "subject": "main-5", "status": "fail"} in rows
    assert any(
        r["status"] == "unchecked" and r["name"] == "pr-state-mismatch" for r in rows
    )
    assert key


# --- the tick -------------------------------------------------------------------


def damaged_page(proj):
    path = notes.questions_path(proj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("intro\n" + notes.BLOCK_START + "\n### x\n")
    return path


def test_tick_survives_damaged_questions_page(proj, cfg_edit, mk_slice, capsys):
    cfg_edit(lambda c: c.update(mode="live"))
    mk_slice(proj, "HELD", hold_question="hold:ROW1--S1")
    mk_slice(proj, "PARKED", waiting_on="owner question some--key")
    mk_slice(proj, "GATE", pr=7)
    mk_slice(proj, "GATE", pr=7)
    path = damaged_page(proj)
    before = path.read_bytes()
    assert tick._pass(proj) == "live"
    out = capsys.readouterr().out
    assert path.read_bytes() == before
    assert "UNCHECKED waiting-on-answered-question" in out
    assert "UNCHECKED held-without-question" in out
    assert "FAIL pr-shared main-7" in out


def test_tick_runs_invariants_in_live_mode(
    proj, cfg_edit, mk_slice, capsys, monkeypatch, gh
):
    gh(graphql={"fail": True}, fail_view=True)
    cfg_edit(lambda c: c.update(mode="live"))
    mk_slice(proj, "GATE", pr=7)
    mk_slice(proj, "GATE", pr=7)
    assert tick._pass(proj) == "live"
    assert "FAIL pr-shared main-7" in capsys.readouterr().out
    text = (store.state_dir(proj) / "STATUS.md").read_text()
    assert text.rstrip().split("\n## ")[-1].startswith("Invariants")
    assert "- pr-shared main-7" in text
    assert "- unchecked: " in text

    def boom(*a, **k):
        raise RuntimeError("secret")

    monkeypatch.setattr(check, "run_invariants", boom)
    assert tick._pass(proj) == "live"
    out = capsys.readouterr().out
    assert "FAIL invariant-error runner" in out and "secret" not in out


def test_tick_alerts_in_headless_mode_only(proj, mk_slice, monkeypatch):
    mk_slice(proj, "GATE", pr=7)
    mk_slice(proj, "GATE", pr=7)
    (store.state_dir(proj) / "PAUSE").write_text("")
    sent = []
    monkeypatch.setattr(tick, "_alert", lambda p, reason, text: sent.append(reason))
    assert tick._pass(proj) == "paused"
    assert sent == ["inv-pr-shared-main-7"]


def test_status_section_is_none_without_findings(proj):
    check.run_invariants(proj, github=False, now=T0)
    text = status.render_status(proj)
    assert text.rstrip().endswith("## Invariants\n- none")


# --- the 2026-11-27 state -------------------------------------------------------

GOLDEN = Path(__file__).parent / "fixtures" / "run_status_2026_11_27" / "state.json"


def test_live_state_copy_finds_todays_cases(proj, cfg_edit, monkeypatch):
    """Slice keys, phases, PR numbers and run ids come from the live state of that day.
    Free text is synthetic. GitHub and git answers are fixed in the fixture."""
    fx = json.loads(GOLDEN.read_text())
    cfg_edit(
        lambda c: c.update(
            mode="live",
            repos=[
                {
                    "name": n,
                    "path": f"/nonexistent/{n}",
                    "slug": f"o/{n}",
                    "base": "main",
                }
                for n in ("cli", "engine")
            ],
        )
    )
    for row in fx["slices"]:
        r, sid = row["key"].split("--", 1)
        s = slices.new_slice(proj, r, sid, repo=row["repo"])
        s.update({k: v for k, v in row.items() if k != "key"})
        slices._save(proj, s)
    for run in fx["runs"]:
        rd = store.run_dir(proj, run["id"])
        store.out_dir(rd).mkdir(parents=True)
        store.write_json(
            rd / "request.json", {"row": run["row"], "slice": run["slice"]}
        )
        store.write_json(rd / "exit", {"code": 0, "reason": "exit"})
    page = "\n".join(
        f"### {q['key']}\n- Question: synthetic\n- Options: approve | keep-held\n"
        + (
            f"- Answer: {q['answer']}\n- Applied: {q['applied']}\n"
            if q["answer"]
            else ""
        )
        for q in fx["questions"]
    )
    path = notes.questions_path(proj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{notes.BLOCK_START}\n{page}\n{notes.BLOCK_END}\n")
    for ev in fx["events"]:
        store.append_event(
            proj, ev["kind"], **{k: v for k, v in ev.items() if k != "kind"}
        )
    store.write_json(
        store.state_dir(proj) / "invariants-state.json", {"offset": 0, "mode": "live"}
    )
    git, hub = fx["synthetic_git"], fx["synthetic_github"]
    monkeypatch.setattr(
        probes,
        "_git_facts",
        lambda src, state, now: (
            {("engine", "feat/date-shift-typed-s1b1"): False},
            git["shipped"],
        ),
    )
    monkeypatch.setattr(
        probes,
        "_github_facts",
        lambda src, state, now: (
            {
                (k.split("#")[0], int(k.split("#")[1])): {
                    "merged_at": None,
                    **f,
                    "head": f["head"] or "x" * 40,
                    "complete": True,
                    "checks": [
                        {"name": n, "state": st, "required": rq}
                        for n, st, rq in f["checks"]
                    ],
                }
                for k, f in hub.items()
            },
            True,
        ),
    )
    now = datetime.datetime.fromisoformat(fx["now"])
    found = check.run_invariants(proj, now=now).results
    for name, res in found.items():
        assert res is not inv.ERROR, name
        assert sorted(res.fail) == fx["expected"].get(name, []), name


# --- Codex round 1 --------------------------------------------------------------


def test_missing_journal_does_not_crash_the_second_scan(proj):
    assert not events_path(proj).exists()
    scan(proj, github=False)
    scan(proj, github=False, now=later(1))


def test_unparseable_journal_line_is_a_finding(proj, mk_slice):
    mk_slice(proj, "GATE")
    scan(proj, github=False)
    with open(events_path(proj), "a") as fh:
        fh.write("{not json\n")
    out = lines(proj, github=False, now=later(1))
    assert "FAIL illegal-move events-unreadable" in out
    assert "inv:illegal-move:events-unreadable" in open_problems(proj)


def test_damaged_invariants_state_is_a_finding(proj, mk_slice):
    mk_slice(proj, "GATE")
    scan(proj, github=False)
    (store.state_dir(proj) / "invariants-state.json").write_text("{broken")
    out = lines(proj, github=False, now=later(1))
    assert "FAIL illegal-move events-unreadable" in out


def test_run_without_request_json_is_an_orphan(proj, cfg_edit):
    cfg_edit(lambda c: c.update(mode="live"))
    rd = store.run_dir(proj, "r9")
    rd.mkdir(parents=True)
    store.write_json(rd / "exit", {"code": 0, "reason": "exit"})
    assert "FAIL orphaned-headless-run r9" in lines(proj, github=False)
    (rd / "request.json").write_text("{bad")
    assert "FAIL orphaned-headless-run r9" in lines(proj, github=False, now=later(1))


def test_old_done_slice_is_still_read(proj, mk_slice, gh):
    key = mk_slice(
        proj,
        "DONE",
        pr=5,
        head=HEAD,
        last_moved_at=(T0 - datetime.timedelta(days=30)).isoformat(),
    )
    gh(graphql={"prs": {"5": gql(state="OPEN")}})
    assert f"FAIL pr-state-mismatch {key}" in lines(proj)


def test_many_done_prs_are_paged_not_dropped(proj, mk_slice, gh, gh_calls):
    nums = range(1, 46)
    for n in nums:
        mk_slice(proj, "DONE", pr=n, head=HEAD)
    gh(graphql={"prs": {str(n): gql(state="MERGED") for n in nums}})
    out = lines(proj)
    assert not any(x.startswith("FAIL") for x in out)
    calls = [c for c in gh_calls() if c[:2] == ["api", "graphql"]]
    assert len(calls) > 1
    assert all(c[-1].count("pullRequest(number:") <= 25 for c in calls)


def test_shipped_doc_outside_every_repo_reads_unchecked(
    proj, cfg_edit, mk_slice, tmp_path
):
    cfg_edit(lambda c: c.update(shipped_doc=str(tmp_path / "elsewhere" / "S.md")))
    key = mk_slice(proj, "DOCUMENT", pr=817)
    notes.problem(
        proj, f"inv:document-without-shipped-entry:{key}", impact="i", fix="f"
    )
    out = lines(proj, github=False)
    assert "UNCHECKED document-without-shipped-entry" in out
    assert f"inv:document-without-shipped-entry:{key}" in open_problems(proj)


def test_graphql_node_without_commit_data_reads_unchecked(proj, mk_slice, gh):
    key = mk_slice(proj, "GATE", pr=5, head=HEAD)
    notes.problem(proj, f"inv:required-check-red:{key}", impact="i", fix="f")
    node = gql()
    node["commits"] = {"nodes": []}
    gh(graphql={"prs": {"5": node}})
    out = lines(proj)
    assert "UNCHECKED required-check-red" in out
    assert f"inv:required-check-red:{key}" in open_problems(proj)


def test_pr_view_without_a_rollup_is_incomplete(monkeypatch):
    repo = {"slug": "o/r", "path": "/nonexistent"}
    doc = {"state": "OPEN", "headRefOid": HEAD, "mergeStateStatus": "BLOCKED"}
    monkeypatch.setattr(probes, "_run", lambda *a, **k: (0, json.dumps(doc)))
    assert probes._view_facts(repo, 5)["complete"] is False
    doc["statusCheckRollup"] = []
    assert probes._view_facts(repo, 5)["complete"] is True


def test_tick_scans_before_reconcile_recreates_the_page(
    proj, cfg_edit, mk_slice, capsys
):
    cfg_edit(lambda c: c.update(mode="live"))
    mk_slice(proj, "HELD", hold_question="hold:ROW1--S1")
    notes.questions_path(proj).unlink(missing_ok=True)
    assert tick._pass(proj) == "live"
    assert "UNCHECKED held-without-question" in capsys.readouterr().out


def test_tick_survives_a_questions_page_that_is_not_utf8(
    proj, cfg_edit, mk_slice, capsys
):
    cfg_edit(lambda c: c.update(mode="live"))
    mk_slice(proj, "HELD", hold_question="hold:ROW1--S1")
    path = notes.questions_path(proj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xfe\x00bad")
    assert tick._pass(proj) == "live"
    assert "UNCHECKED held-without-question" in capsys.readouterr().out


def test_damaged_slice_file_does_not_close_its_problem(proj, mk_slice):
    mk_slice(proj, "GATE", pr=7)
    b = mk_slice(proj, "GATE", pr=7)
    scan(proj, github=False)
    assert "inv:pr-shared:main-7" in open_problems(proj)
    slices.slice_path(proj, b).write_text("{broken")
    out = lines(proj, github=False, now=later(1))
    assert "inv:pr-shared:main-7" in open_problems(proj)
    assert "UNCHECKED pr-shared" in out


def test_damaged_slice_file_does_not_close_its_per_slice_problem(proj, mk_slice):
    key = mk_slice(proj, "HELD")  # an owner hold with no question: I11 fails
    assert f"FAIL held-without-question {key}" in lines(proj, github=False)
    slices.slice_path(proj, key).write_text("{broken")
    out = lines(proj, github=False, now=later(1))
    assert f"inv:held-without-question:{key}" in open_problems(proj)
    assert "UNCHECKED held-without-question" in out


def test_graphql_commit_without_a_rollup_field_reads_unchecked(proj, mk_slice, gh):
    key = mk_slice(proj, "GATE", pr=5, head=HEAD)
    notes.problem(proj, f"inv:required-check-red:{key}", impact="i", fix="f")
    node = gql()
    del node["commits"]["nodes"][0]["commit"]["statusCheckRollup"]
    gh(graphql={"prs": {"5": node}})
    assert "UNCHECKED required-check-red" in lines(proj)
    assert f"inv:required-check-red:{key}" in open_problems(proj)


def test_state_object_without_an_offset_is_damaged(proj, mk_slice):
    key = mk_slice(proj, "GATE", pr=7)
    scan(proj, github=False)
    store.write_json(store.state_dir(proj) / "invariants-state.json", {"mode": "live"})
    out = lines(proj, github=False, now=later(1))
    assert any("events-unreadable" in x and "FAIL" in x for x in out), key


@pytest.mark.parametrize("offset", ["12", -1])
def test_invalid_state_offset_is_repaired(proj, mk_slice, offset):
    key = mk_slice(proj, "GATE", pr=7)
    move_event(proj, key, "VERIFY", "GATE")
    scan(proj, github=False)
    store.write_json(
        store.state_dir(proj) / "invariants-state.json",
        {"mode": "live", "offset": offset},
    )
    out = lines(proj, github=False, now=later(1))
    assert any("events-unreadable" in x and "FAIL" in x for x in out), key
    saved_offset = state_file(proj)["offset"]
    assert type(saved_offset) is int
    assert saved_offset >= 0


def test_missing_state_file_is_still_a_first_scan(proj, mk_slice):
    mk_slice(proj, "GATE", pr=7)
    (store.state_dir(proj) / "invariants-state.json").unlink(missing_ok=True)
    assert not any("events-unreadable" in x for x in lines(proj, github=False))
