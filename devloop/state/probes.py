"""The I/O side of the invariants: git, gh, run directories and the event journal.

`build_snapshot` reads everything the checks need and returns it with the next
`invariants-state.json` content. The caller writes that state only after the findings are
recorded, so a failed scan reads the same events again.
"""

import datetime
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from devloop import store

from . import invariants as inv
from .invariants import UNCHECKED, Snapshot

FETCH_REUSE = datetime.timedelta(minutes=5)
GH_REUSE = datetime.timedelta(minutes=10)
GH_KEEP = datetime.timedelta(days=1)
MAX_PAGES = 10
PR_CHUNK = 25  # pull requests per GraphQL call, so a long DONE history stays under the size limit
CONTEXTS = (
    "contexts(first: 50{after}) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ "
    "__typename ... on CheckRun {{ name conclusion status isRequired(pullRequestNumber: {n}) }} "
    "... on StatusContext {{ context state isRequired(pullRequestNumber: {n}) }} }} }}"
)
PR_FIELDS = "state mergedAt headRefOid mergeStateStatus"


@dataclass
class Sources:
    """What the existing owners (slices, notes, board, merge) hand to the probes."""

    mode: str
    slices: list
    transitions: dict
    questions: dict | None
    lifts: dict
    merges: dict
    repos: dict = field(default_factory=dict)  # name -> path, slug, base, required
    # (repo name, path inside the repo); (None, None) when shipped_doc is set but no repo holds it
    shipped: tuple | None = None
    unreadable: list = field(
        default_factory=list
    )  # stems of slice files that did not load
    state_damaged: bool = False  # invariants-state.json was unreadable


def _run(argv, cwd=None, timeout=120):
    try:
        r = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 255, ""
    return r.returncode, r.stdout


def _git(repo, *args):
    return _run(["git", "-C", repo["path"], *args])


def _fetch(repo, name, state, now):
    """One `git fetch` per repo, reused for five minutes after it worked.

    The fetch writes FETCH_HEAD and remote-tracking refs: that follows plan S1, which allows git
    metadata writes (the invariants never touch a slice, a run or a question).
    """
    last = state["fetch"].get(name)
    if last and now - inv.ts(last) < FETCH_REUSE:
        return True
    if _git(repo, "fetch", "-q", "origin")[0] != 0:
        state["fetch"].pop(name, None)
        return False
    state["fetch"][name] = now.isoformat()
    return True


def _ancestor(repo, branch):
    if _git(repo, "rev-parse", "--verify", "-q", f"origin/{branch}")[0] != 0:
        return UNCHECKED
    rc = _git(
        repo,
        "merge-base",
        "--is-ancestor",
        f"origin/{repo['base']}",
        f"origin/{branch}",
    )[0]
    return {0: True, 1: False}.get(rc, UNCHECKED)


def _git_facts(src, state, now):
    """Ancestor results and the shipped log text. A failed fetch reads unchecked."""
    ancestors, shipped = {}, None
    fetched = {}

    def fetch(name):
        if name not in fetched:
            repo = src.repos.get(name)
            fetched[name] = bool(repo) and _fetch(repo, name, state, now)
        return fetched[name]

    for s in src.slices:
        if s["branch"] and s["phase"] in ("GATE", "REVIEW"):
            slot = (s["repo"], s["branch"])
            ok = fetch(s["repo"])
            ancestors[slot] = (
                _ancestor(src.repos[s["repo"]], s["branch"]) if ok else UNCHECKED
            )
    if src.shipped:
        name, rel = src.shipped
        wanted = any(
            s["pr"] is not None and s["phase"] in ("DOCUMENT", "DONE")
            for s in src.slices
        )
        if wanted:
            shipped = UNCHECKED
            if name is not None and fetch(name):
                repo = src.repos[name]
                rc, text = _git(repo, "show", f"origin/{repo['base']}:{rel}")
                shipped = text if rc == 0 else UNCHECKED
        else:
            shipped = ""
    return ancestors, shipped


def _checks(nodes):
    found = []
    for n in nodes or []:
        if n.get("__typename") == "CheckRun":
            found.append(
                {
                    "name": n["name"],
                    "state": n.get("conclusion") or "",
                    "required": n.get("isRequired"),
                }
            )
        else:
            found.append(
                {
                    "name": n.get("context"),
                    "state": n.get("state") or "",
                    "required": n.get("isRequired"),
                }
            )
    return found


def _page_query(owner, repo_name, n, cursor):
    body = CONTEXTS.format(after=f', after: "{cursor}"', n=n)
    return (
        f'query {{ repository(owner: "{owner}", name: "{repo_name}") {{ p{n}: pullRequest(number: {n}) '
        f"{{ commits(last: 1) {{ nodes {{ commit {{ oid statusCheckRollup {{ {body} }} }} }} }} }} }} }} }}"
    )


def _graphql(slug, query, cwd):
    rc, out = _run(["gh", "api", "graphql", "-f", f"query={query}"], cwd=cwd)
    try:
        repo = (
            (json.loads(out).get("data") or {}).get("repository") if rc == 0 else None
        )
    except ValueError:
        return None
    return repo if isinstance(repo, dict) else None


def _node_facts(slug, n, node, cwd):
    """Facts from one pull request node, following context pages on the same head."""
    commit = (((node.get("commits") or {}).get("nodes")) or [{}])[0].get("commit") or {}
    rollup = commit.get("statusCheckRollup")
    # No commit data at all is a reply that lost the checks; a null rollup on a real commit
    # means the PR has no checks yet.
    # A commit that has an oid but no rollup field is also a lost reply.
    checks = []
    complete = bool(commit.get("oid")) and "statusCheckRollup" in commit
    if rollup:
        page = rollup["contexts"]
        checks = _checks(page["nodes"])
        owner, name = slug.split("/")
        for _ in range(MAX_PAGES):
            info = page["pageInfo"]
            if not info["hasNextPage"]:
                break
            repo = _graphql(slug, _page_query(owner, name, n, info["endCursor"]), cwd)
            nxt = ((repo or {}).get(f"p{n}") or {}).get("commits", {}).get("nodes") or [
                {}
            ]
            more = nxt[0].get("commit") or {}
            if more.get("oid") != commit.get("oid") or not more.get(
                "statusCheckRollup"
            ):
                complete = False
                break
            page = more["statusCheckRollup"]["contexts"]
            checks += _checks(page["nodes"])
        else:
            complete = False
        complete = complete and not page["pageInfo"]["hasNextPage"]
    return {
        "state": node["state"],
        "merged_at": node.get("mergedAt"),
        "head": node["headRefOid"],
        "merge_state": node.get("mergeStateStatus"),
        "checks": checks,
        "complete": complete,
    }


def _graphql_prs(repo, numbers):
    slug = repo["slug"]
    owner, name = slug.split("/")
    cwd = repo["path"] if Path(repo["path"]).is_dir() else None
    contexts = lambda n: CONTEXTS.format(after="", n=n)
    parts = lambda chunk: " ".join(
        f"p{n}: pullRequest(number: {n}) {{ {PR_FIELDS} commits(last: 1) {{ nodes {{ commit "
        f"{{ oid statusCheckRollup {{ {contexts(n)} }} }} }} }} }}"
        for n in chunk
    )
    found = {}
    for i in range(0, len(numbers), PR_CHUNK):
        chunk = numbers[i : i + PR_CHUNK]
        data = _graphql(
            slug,
            f'query {{ repository(owner: "{owner}", name: "{name}") {{ {parts(chunk)} }} }}',
            cwd,
        )
        for n in chunk:
            node = (data or {}).get(f"p{n}")
            try:
                found[n] = _node_facts(slug, n, node, cwd) if node else None
            except (KeyError, TypeError, ValueError):
                found[n] = None
    return found


def _view_facts(repo, n):
    rc, out = _run(
        [
            "gh",
            "pr",
            "view",
            str(n),
            "-R",
            repo["slug"],
            "--json",
            "state,mergedAt,headRefOid,mergeStateStatus,statusCheckRollup",
        ],
        cwd=repo["path"] if Path(repo["path"]).is_dir() else None,
    )
    try:
        doc = json.loads(out) if rc == 0 else None
        checks = [
            {
                "name": e.get("name") or e.get("context"),
                "state": str(e.get("conclusion") or e.get("state") or "").upper(),
                "required": None,
            }
            for e in doc.get("statusCheckRollup") or []
        ]
        return {
            "state": doc["state"],
            "merged_at": doc.get("mergedAt"),
            "head": doc["headRefOid"],
            "merge_state": doc.get("mergeStateStatus"),
            "checks": checks,
            "complete": isinstance(doc.get("statusCheckRollup"), list),
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _github_facts(src, state, now):
    """(prs, usable). A cached fact is reused for ten minutes while the slice head holds."""
    prs, wanted = {}, 0
    cache, tried = state["gh"], state["gh_try"]
    by_repo = {}
    for s in src.slices:
        if inv.wants_pr(s, now):
            by_repo.setdefault(s["repo"], {})[s["pr"]] = s["head"]
    for name, numbers in by_repo.items():
        repo = src.repos.get(name)
        wanted += len(numbers)
        todo = []
        for n, head in numbers.items():
            hit = cache.get(f"{name}#{n}")
            if hit and hit["head"] == head and now - inv.ts(hit["at"]) < GH_REUSE:
                prs[(name, n)] = hit["facts"]
            else:
                todo.append(n)
        if not todo or repo is None or not repo["slug"]:
            prs.update({(name, n): UNCHECKED for n in todo})
            continue
        facts = _graphql_prs(repo, todo)
        for n in todo:
            key = f"{name}#{n}"
            if facts.get(n) is None and not (
                key in tried and now - inv.ts(tried[key]) < GH_REUSE
            ):
                tried[key] = now.isoformat()  # one fallback call per PR per ten minutes
                facts[n] = _view_facts(repo, n)
            if facts.get(n) is None:
                prs[(name, n)] = UNCHECKED
            else:
                prs[(name, n)] = facts[n]
                cache[key] = {
                    "at": now.isoformat(),
                    "head": numbers[n],
                    "facts": facts[n],
                }
    for table in (cache, tried):
        for key in [
            k
            for k, v in table.items()
            if now - inv.ts(v["at"] if isinstance(v, dict) else v) > GH_KEEP
        ]:
            del table[key]
    usable = not wanted or any(v is not UNCHECKED for v in prs.values())
    return prs, usable


def _read_events(project, state, damaged=False):
    """(moves, new offset, unreadable). The first scan reads none.

    `unreadable` is true when a complete journal line did not parse, or when the stored offset
    was lost to a damaged state file: either way moves may have gone unchecked.
    """
    path = store.state_dir(project) / "events.jsonl"
    if not path.exists():
        return [], 0, damaged
    size = path.stat().st_size
    off = state.get("offset")
    if off is None or off > size:
        return [], size, damaged
    with open(path, "rb") as fh:
        fh.seek(off)
        chunk = fh.read(size - off)
    chunk = chunk[: chunk.rfind(b"\n") + 1]
    moves, lost = [], damaged
    for raw in chunk.decode("utf-8", "replace").splitlines():
        if not raw.strip():
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            lost = True
            continue
        if not isinstance(ev, dict):
            lost = True
        elif ev.get("kind") == "slice-moved":
            moves.append(ev)
    return moves, off + len(chunk), lost


def _read_runs(project):
    """Headless run directories. Activity is the newest mtime of the files the wrapper watches."""
    root = store.state_path(project) / "runs"
    found = []
    for rd in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            req = store.read_json(rd / "request.json")
        except store.StoreError:
            req = {}  # the run still exists: keep its exit and activity as evidence
        out = req.get("out")
        files = [
            rd / "exit",
            store.out_dir(rd) / "log",
            *([Path(out)] if isinstance(out, str) else []),
        ]
        times = [f.stat().st_mtime for f in files if f.is_file()]
        found.append(
            {
                "id": rd.name,
                "key": f"{req['row']}--{req['slice']}"
                if req.get("row") and req.get("slice")
                else None,
                "exited": (rd / "exit").is_file(),
                "closed": any((rd / m).is_file() for m in inv.FINAL_MARKERS),
                "active": max(times) if times else None,
            }
        )
    return found


def build_snapshot(project, src, state, *, github, now):
    """The snapshot and the state to store once the scan is recorded."""
    nxt = json.loads(
        json.dumps(state)
    )  # the stored copy stays as it was until the scan ends
    for slot in ("fetch", "gh", "gh_try"):
        nxt.setdefault(slot, {})
    moves, offset, lost = _read_events(project, state, src.state_damaged)
    ancestors, shipped = _git_facts(src, nxt, now)
    prs, usable = _github_facts(src, nxt, now) if github else ({}, False)
    snap = Snapshot(
        now=now,
        mode=src.mode,
        slices=src.slices,
        transitions=src.transitions,
        questions=src.questions,
        lifts=src.lifts,
        moves=moves,
        moves_unreadable=lost,
        unreadable=src.unreadable,
        prev_mode=state.get("mode"),
        runs=_read_runs(project),
        shipped=shipped,
        merges=src.merges,
        ancestors=ancestors,
        prs=prs,
        github=usable,
        required={n: r["required"] for n, r in src.repos.items()},
    )
    nxt["offset"], nxt["mode"] = offset, src.mode
    return snap, nxt
