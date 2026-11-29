"""The invariants: pure checks over a Snapshot. No file, git or gh access happens here.

Every check is one `INVARIANTS` entry, `run` is the only runner and `record` the only writer
of `inv:` problems. A check returns (subject, "fail" | "unchecked") pairs, and no pair means
it passed. Subject `*` stands for the whole check (for example `gh` is down).
"""

import datetime
import re
from dataclasses import dataclass, field
from typing import NamedTuple

from . import phases

FAIL, UNCHECK = "fail", "unchecked"
ERROR = "error"
WHOLE = "*"
SHIPPED_WINDOW = datetime.timedelta(hours=2)
STALE_AFTER = datetime.timedelta(hours=12)
RED = ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED")
WORDS = ("owner", "question")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
FINAL_MARKERS = ("applied", "rejected", "released", "discarded")


class _Unchecked:
    def __repr__(self):
        return "UNCHECKED"


UNCHECKED = _Unchecked()


@dataclass
class Snapshot:
    """Everything the checks read. A value of UNCHECKED means the probe could not get it."""

    now: datetime.datetime = None
    mode: str = "headless"
    slices: list = field(default_factory=list)
    transitions: dict = field(default_factory=dict)  # the headless move table
    questions: dict | None = field(default_factory=dict)  # key -> {answered, accepted}
    lifts: dict = field(default_factory=dict)  # slice key -> answer lifts its hold
    moves: list = field(default_factory=list)  # slice-moved events since the offset
    prev_mode: str | None = None
    runs: list = field(default_factory=list)  # {id, key|None, exited, closed, active}
    moves_unreadable: bool = False  # the journal or its stored offset could not be read
    unreadable: list = field(
        default_factory=list
    )  # stems of slice files that did not load
    shipped: object = None  # text of the shipped log, UNCHECKED, or None when not set
    merges: dict = field(default_factory=dict)  # the merge ledger
    ancestors: dict = field(default_factory=dict)  # (repo, branch) -> bool | UNCHECKED
    prs: dict = field(default_factory=dict)  # (repo, pr) -> facts | UNCHECKED
    github: bool = True
    required: dict = field(default_factory=dict)  # repo -> configured required names


class Result(NamedTuple):
    fail: set
    unchecked: set
    whole: bool


class Inv(NamedTuple):
    name: str
    check: object
    impact: str
    fix: str


def ts(text):
    when = datetime.datetime.fromisoformat(text)
    return when if when.tzinfo else when.replace(tzinfo=datetime.UTC)


def same_head(oid, head):
    """The abbreviated-head rule `merge` uses: a short head matches by prefix."""
    return (
        isinstance(oid, str)
        and bool(head)
        and (oid == head or (len(head) >= 7 and oid.startswith(head)))
    )


def wants_pr(s, now):
    """A slice whose PR the GitHub checks read: active or DONE. No age cutoff: an old
    slice that fails must not drop out silently."""
    if s["pr"] is None:
        return False
    return s["phase"] == "DONE" or s["phase"] in phases.ACTIVE_PHASES


def _owner_hold(s):
    return s["phase"] == "HELD" or (
        s["phase"] == "PARKED" and s["park_reason"] in phases.OWNER_PARKS
    )


# --- the checks -----------------------------------------------------------------


def plan_in_build_phase(snap):
    return [
        (s["key"], FAIL)
        for s in snap.slices
        if phases.kind_for_key(s["key"]) == "plan"
        and s["phase"] in phases.PLAN_BAD_PHASES
    ]


def _merge_old_enough(snap, s):
    """True or False when the merge age is known, else None."""
    facts = snap.prs.get((s["repo"], s["pr"]))
    if isinstance(facts, dict) and facts["state"] == "MERGED" and facts["merged_at"]:
        return snap.now - ts(facts["merged_at"]) >= SHIPPED_WINDOW
    # The ledger time is when we recorded the merge, never before it happened.
    for rec in snap.merges.values():
        mine = rec.get("key") == s["key"] and rec.get("pr") == s["pr"]
        if mine and snap.now - ts(rec["at"]) >= SHIPPED_WINDOW:
            return True
    return None


def document_without_shipped_entry(snap):
    if snap.shipped is None:
        return []
    out = []
    for s in snap.slices:
        if s["pr"] is None or s["phase"] not in ("DOCUMENT", "DONE"):
            continue
        old = _merge_old_enough(snap, s)
        if old is None or old and snap.shipped is UNCHECKED:
            out.append((s["key"], UNCHECK))
        elif old:
            label = re.escape(s["repo"])
            found = re.search(
                rf"(?<![\w-]){label}\s*#{s['pr']}(?!\d)", snap.shipped, re.IGNORECASE
            )
            if not found:
                out.append((s["key"], FAIL))
    return out


def waiting_on_answered_question(snap):
    out = []
    for s in snap.slices:
        text = f"{s['waiting_on'] or ''} {s['next_action'] or ''}"
        if not any(w in text.lower() for w in WORDS):
            continue
        if snap.questions is None:
            return [(WHOLE, UNCHECK)]
        for token in {t.rstrip(".,;:)") for t in TOKEN.findall(text)}:
            near = [k for k in snap.questions if k.startswith(token + "--")]
            key = (
                token
                if token in snap.questions
                else (near[0] if len(near) == 1 else None)
            )
            if key and snap.questions[key]["answered"]:
                out.append((s["key"], FAIL))
                break
    return out


def _latest_go(s):
    entries = [
        e
        for kind, e in (s["evidence"].get(s["head"]) or {}).items()
        if kind.startswith("code:")
    ]
    return bool(entries) and max(entries, key=lambda e: e["at"])["verdict"] == "GO"


def gate_branch_lacks_main(snap):
    out = []
    for s in snap.slices:
        if not s["branch"] or not (
            s["phase"] == "GATE" or (s["phase"] == "REVIEW" and _latest_go(s))
        ):
            continue
        behind = snap.ancestors.get((s["repo"], s["branch"]), UNCHECKED)
        if behind is UNCHECKED:
            out.append((s["key"], UNCHECK))
        elif not behind:
            out.append((s["key"], FAIL))
    return out


def _github(snap, decide):
    """Run `decide(slice, facts)` over the slices with a PR; GitHub trouble reads unchecked."""
    mine = [s for s in snap.slices if wants_pr(s, snap.now)]
    if not mine:
        return []
    if not snap.github:
        return [(WHOLE, UNCHECK)]
    out = []
    for s in mine:
        facts = snap.prs.get((s["repo"], s["pr"]), UNCHECKED)
        verdict = UNCHECK if facts is UNCHECKED else decide(s, facts)
        if verdict:
            out.append((s["key"], verdict))
    return out


def pr_state_mismatch(snap):
    def decide(s, f):
        before = s["phase"] in phases.ACTIVE_PHASES[:-1]
        if before and f["state"] in ("MERGED", "CLOSED"):
            return FAIL
        return (
            FAIL
            if s["phase"] in ("DOCUMENT", "DONE") and f["state"] == "OPEN"
            else None
        )

    return _github(snap, decide)


def head_mismatch(snap):
    def decide(s, f):
        if f["state"] != "OPEN":
            return None
        if not s["head"]:
            return UNCHECK  # nothing to compare the PR head with
        return None if same_head(f["head"], s["head"]) else FAIL

    return _github(snap, decide)


def required_check_red(snap):
    def decide(s, f):
        if s["phase"] not in ("VERIFY", "REVIEW", "GATE") or f["state"] != "OPEN":
            return None
        named = snap.required.get(s["repo"], frozenset())
        reds = [c for c in f["checks"] if c["state"] in RED]
        if any(c["required"] or c["name"] in named for c in reds):
            return FAIL
        if f["merge_state"] == "BLOCKED" and reds:
            return FAIL
        unproven = any(c["required"] is None and c["name"] not in named for c in reds)
        return (
            UNCHECK if unproven or not f["complete"] or not f["merge_state"] else None
        )

    return _github(snap, decide)


def _legal(snap, mode, kind, frm, to):
    table = (
        snap.transitions
        if mode == "headless"
        else phases.live_moves(snap.transitions, kind)
    )
    return to in table.get(frm, ())


def illegal_move(snap):
    verdicts = {}
    if snap.moves_unreadable:
        verdicts["events-unreadable"] = FAIL
    for ev in snap.moves:
        key, frm, to = ev["key"], ev["from"], ev["to"]
        kind = phases.kind_for_key(key)
        if kind == "plan" and to in phases.PLAN_BAD_PHASES:
            verdict = FAIL
        else:
            prev = snap.prev_mode or snap.mode
            now_ok = _legal(snap, snap.mode, kind, frm, to)
            then_ok = now_ok if prev == snap.mode else _legal(snap, prev, kind, frm, to)
            verdict = (
                None
                if now_ok and then_ok
                else FAIL
                if not (now_ok or then_ok)
                else UNCHECK
            )
        if verdict and verdicts.get(key) != FAIL:
            verdicts[key] = verdict
    return list(verdicts.items())


def held_without_question(snap):
    out = []
    for s in snap.slices:
        if not _owner_hold(s):
            continue
        hq = s["hold_question"]
        if not hq:
            out.append((s["key"], FAIL))
        elif snap.questions is None:
            out.append((WHOLE, UNCHECK))
        elif hq not in snap.questions:
            out.append((s["key"], FAIL))
        elif snap.lifts.get(s["key"]) and (
            s["phase"] == "HELD" or not s["owner_answered"]
        ):
            out.append(
                (s["key"], FAIL)
            )  # an answer that lifts the hold was never applied
    return out


def stale_slice(snap):
    out = []
    for s in snap.slices:
        if s["phase"] not in phases.ACTIVE_PHASES or s["waiting_on"]:
            continue
        cutoff = snap.now - STALE_AFTER
        if ts(s["last_moved_at"]) >= cutoff:
            continue
        fresh = [
            r
            for r in snap.runs
            if r["active"] is not None and r["active"] >= cutoff.timestamp()
        ]
        if any(r["key"] == s["key"] for r in fresh):
            continue
        # A fresh run whose request is unreadable might be this slice's: do not call it stale.
        out.append(
            (s["key"], UNCHECK if any(r["key"] is None for r in fresh) else FAIL)
        )
    return out


def orphaned_headless_run(snap):
    if snap.mode != "live":
        return []
    orphans = {r["id"] for r in snap.runs if r["exited"] and not r["closed"]}
    out = [(rid, FAIL) for rid in orphans]
    out += [(s["key"], FAIL) for s in snap.slices if s["run"] in orphans]
    return out


def pr_shared(snap):
    groups = {}
    for s in snap.slices:
        if s["pr"] is not None and s["phase"] not in ("DONE", "PARKED", "HELD"):
            groups.setdefault((s["repo"], s["pr"]), []).append(s["key"])
    return [(f"{r}-{n}", FAIL) for (r, n), keys in groups.items() if len(keys) > 1]


INVARIANTS = (
    Inv(
        "plan-in-build-phase",
        plan_in_build_phase,
        "a plan slice sits in a build phase",
        "move it to PLAN, REVIEW or DONE",
    ),
    Inv(
        "document-without-shipped-entry",
        document_without_shipped_entry,
        "a merged PR has no line in the shipped log",
        "run the tech writer for it",
    ),
    Inv(
        "waiting-on-answered-question",
        waiting_on_answered_question,
        "a slice waits on a question the owner answered",
        "apply the answer and clear the wait",
    ),
    Inv(
        "gate-branch-lacks-main",
        gate_branch_lacks_main,
        "a gated branch is behind its base",
        "merge the base into the branch and test again",
    ),
    Inv(
        "pr-state-mismatch",
        pr_state_mismatch,
        "the slice phase and its PR state disagree",
        "move the slice to match the PR",
    ),
    Inv(
        "head-mismatch",
        head_mismatch,
        "the slice head is not the PR head",
        "record the PR head on the slice",
    ),
    Inv(
        "illegal-move",
        illegal_move,
        "a slice moved in a way the table does not allow, or the move journal was unreadable",
        "check the slice, then close this problem",
    ),
    Inv(
        "held-without-question",
        held_without_question,
        "an owner hold has no open question or an unapplied answer",
        "re-ask the question or apply the answer",
    ),
    Inv(
        "stale-slice",
        stale_slice,
        "an active slice has not moved for 12 hours",
        "find the stalled worker and restart it",
    ),
    Inv(
        "required-check-red",
        required_check_red,
        "a required check is red, so the PR cannot merge",
        "fix the check or wait for the fix",
    ),
    Inv(
        "orphaned-headless-run",
        orphaned_headless_run,
        "a finished run was never applied",
        "apply, release or discard the run",
    ),
    Inv(
        "pr-shared",
        pr_shared,
        "two open slices share one PR",
        "close or park one of them",
    ),
)
ERROR_IMPACT = "an invariant check could not run"
ERROR_FIX = "read the tick output and fix the check"


# --- running and recording ------------------------------------------------------


def run(snap) -> dict:
    """Every check, each on its own: a check that raises does not stop the others."""
    out = {}
    for entry in INVARIANTS:
        try:
            pairs = entry.check(snap)
        except Exception:  # noqa: BLE001 - one broken check must not hide the rest
            out[entry.name] = ERROR
            continue
        # A damaged slice file hid its slice from every check: its problems stay open, and
        # a subject that cannot be named (a shared PR) is unchecked as a whole.
        out[entry.name] = Result(
            {s for s, k in pairs if k == FAIL},
            {s for s, k in pairs if k == UNCHECK and s != WHOLE} | set(snap.unreadable),
            any(s == WHOLE for s, k in pairs)
            or (entry.name == "pr-shared" and bool(snap.unreadable)),
        )
    return out


def render_lines(out) -> list:
    """`FAIL <name> <subject>` then `UNCHECKED <name>`; subjects are keys, run ids, repo-pr."""
    fails, unchecked = [], []
    for name, res in out.items():
        if res is ERROR:
            fails.append(f"FAIL invariant-error {name}")
            continue
        fails += [f"FAIL {name} {s}" for s in sorted(res.fail)]
        if res.unchecked or res.whole:
            unchecked.append(f"UNCHECKED {name}")
    return fails + unchecked


def rows(out) -> list:
    found = []
    for name, res in out.items():
        if res is ERROR:
            found.append({"name": "invariant-error", "subject": name, "status": FAIL})
            continue
        found += [
            {"name": name, "subject": s, "status": FAIL} for s in sorted(res.fail)
        ]
        found += [
            {"name": name, "subject": s, "status": UNCHECK}
            for s in sorted(res.unchecked)
        ]
        if res.whole:
            found.append({"name": name, "subject": WHOLE, "status": UNCHECK})
    return found


def record(out, sink, alert=None) -> None:
    """Write `inv:<name>:<subject>` problems for failures and close the ones that cleared.

    `sink` has open_keys(), upsert(key, impact, fix) and close(key). A first sighting calls
    `alert(reason, text)` before it writes, so a crash after the write cannot lose the alert.
    """
    opened = sink.open_keys()
    texts = {e.name: (e.impact, e.fix) for e in INVARIANTS}
    texts["invariant-error"] = (ERROR_IMPACT, ERROR_FIX)

    def put(name, subject):
        key = f"inv:{name}:{subject}"
        if name == "illegal-move" and key in opened:
            return  # an event fact: a replayed event adds no sighting
        if key not in opened and alert:
            alert(f"inv-{name}-{subject}", f"Dev loop check failed: {name} {subject}.")
        sink.upsert(key, *texts[name])

    for name, res in out.items():
        if res is ERROR:
            put("invariant-error", name)
            continue
        for subject in sorted(res.fail):
            put(name, subject)
    for key in sorted(opened):
        name, _, subject = key[len("inv:") :].partition(":")
        if name == "invariant-error":
            if isinstance(out.get(subject), Result):
                sink.close(key)
            continue
        res = out.get(name)
        if not isinstance(res, Result) or name == "illegal-move" or res.whole:
            continue
        if subject not in res.fail and subject not in res.unchecked:
            sink.close(key)
