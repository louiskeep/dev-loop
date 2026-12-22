"""Review and test receipts, kept as GitHub commit statuses on the exact head.

A commit status names one SHA, so a new commit starts with no receipts, and a
branch-protection rule can require the same contexts on the server. This is the
commit-status pattern GitHub documents for external checks
(https://docs.github.com/en/rest/commits/statuses). The loop keeps no state of
its own: a receipt is read back from GitHub every time.

`check_pr` is the one place that decides whether a pull request may merge.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import carry

PREFIX = "loop/"
DEFAULT_BASES = ("main", "master")
DEFAULT_GATES = {
    "R0": ["tests"],
    "R1": ["tests", "review-codex"],
    "R2": ["tests", "review-codex", "review-dennis"],
    "R3": ["tests", "review-codex", "review-dennis", "owner"],
}
STATES = ("success", "failure", "pending")
NOTE_MAX = 140  # GitHub's limit on a status description

_NAME = re.compile(r"[a-z][a-z0-9-]{0,40}")
_SHA = re.compile(r"[0-9a-f]{40}")
_SLUG = re.compile(r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
_RISK = re.compile(r"risk:(R[0-3])")


class ReceiptError(Exception):
    """A receipt could not be read or written. The message is safe to show."""


def load_config(path: str | os.PathLike | None = None) -> dict:
    """The project config, or {} when there is none. A file that exists but
    cannot be read is an error: a broken config must not fall back to defaults."""
    chosen = path or os.environ.get("DEVLOOP_PROJECT")
    target = Path(chosen) if chosen else Path.home() / ".config/devloop/project.json"
    if not target.exists():
        return {}
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReceiptError(f"cannot read the project config {target}") from exc
    if not isinstance(loaded, dict):
        raise ReceiptError(f"the project config {target} is not a JSON object")
    return loaded


def base_branches(config: dict) -> set[str]:
    repos = config.get("repos") or []
    named = {r["base"] for r in repos if isinstance(r, dict) and r.get("base")}
    return set(DEFAULT_BASES) | named


def governed(config: dict, slug: str) -> bool:
    """Whether the loop's merge rule covers this repo: every repo when the config
    names none, else only the ones it names."""
    slugs = {r.get("slug") for r in config.get("repos") or [] if isinstance(r, dict)}
    return not slugs or slug in slugs


def gates_for(config: dict, risk: str) -> list[str]:
    configured = (config.get("gates") or {}).get(risk)
    return list(configured) if configured is not None else list(DEFAULT_GATES[risk])


def gh_api(args: list[str]):
    """Run `gh api` and return the parsed JSON. REST only, so it works wherever gh does."""
    try:
        done = subprocess.run(
            ["gh", "api", *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReceiptError("gh did not run") from exc
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
        raise ReceiptError(f"gh api {args[0]} failed: {tail[0][:200]}")
    try:
        return json.loads(done.stdout) if done.stdout.strip() else None
    except ValueError as exc:
        raise ReceiptError(f"gh api {args[0]} returned no JSON") from exc


def _git(cwd, *args) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def repo_slug(cwd) -> str:
    url = _git(cwd, "remote", "get-url", "origin")
    match = _SLUG.search(url or "")
    if not match:
        raise ReceiptError("no origin remote that names OWNER/REPO; pass --repo")
    return f"{match.group(1)}/{match.group(2)}"


def resolve_sha(cwd, rev: str) -> str:
    if _SHA.fullmatch(rev):
        return rev
    sha = _git(cwd, "rev-parse", "--verify", f"{rev}^{{commit}}")
    if not sha:
        raise ReceiptError(f"{rev} is not a commit here")
    return sha


def set_receipt(slug, sha, name, state, note, *, api=gh_api) -> None:
    if not _NAME.fullmatch(name):
        raise ReceiptError(
            f"receipt name {name!r} must be lower-case words and hyphens"
        )
    if state not in STATES:
        raise ReceiptError(f"state must be one of {', '.join(STATES)}")
    if not _SHA.fullmatch(sha):
        raise ReceiptError("a receipt needs the full 40-character commit id")
    api(
        [
            f"repos/{slug}/statuses/{sha}",
            "-f",
            f"state={state}",
            "-f",
            f"context={PREFIX}{name}",
            "-f",
            f"description={note[:NOTE_MAX]}",
        ]
    )


def read_receipts(slug, sha, *, api=gh_api) -> dict[str, dict]:
    """The latest receipt per name on `sha`. GitHub lists statuses newest first."""
    latest: dict[str, dict] = {}
    for page in range(1, 6):
        batch = (
            api([f"repos/{slug}/commits/{sha}/statuses?per_page=100&page={page}"]) or []
        )
        for status in batch:
            context = status.get("context", "")
            if context.startswith(PREFIX):
                latest.setdefault(
                    context[len(PREFIX) :],
                    {
                        "state": status.get("state"),
                        "note": status.get("description") or "",
                    },
                )
        if len(batch) < 100:
            break
    return latest


def risk_of(labels: list[str]) -> str | None:
    """The highest risk label. Risk only rises, so two labels mean the higher one."""
    found = [m.group(1) for label in labels if (m := _RISK.fullmatch(label))]
    return max(found) if found else None


def check_pr(slug, number, head, config, *, api=gh_api) -> list[str]:
    """Why pull request `number` may not merge at `head`; an empty list means it may."""
    pr = api([f"repos/{slug}/pulls/{number}"])
    if not isinstance(pr, dict) or "head" not in pr:
        raise ReceiptError(f"could not read pull request {number} in {slug}")
    if pr.get("state") != "open":
        return [f"pull request {number} is {pr.get('state')}, not open"]
    problems = []
    actual = pr["head"]["sha"]
    if head != actual:
        problems.append(f"the pull request head is {actual[:9]}, not {head[:9]}")
    if pr["base"]["ref"] not in base_branches(config):
        return problems
    risk = risk_of([label["name"] for label in pr.get("labels", [])])
    if risk is None:
        return [*problems, "the pull request has no risk label (risk:R0 to risk:R3)"]
    have = read_receipts(slug, actual, api=api)
    for name in gates_for(config, risk):
        state = have.get(name, {}).get("state")
        if state != "success":
            problems.append(
                f"{PREFIX}{name} is {state or 'missing'} on {actual[:9]} ({risk})"
            )
    return problems


def carry_receipts(cwd, slug, base, old, new, *, api=gh_api) -> list[str]:
    """Copy the receipts of `old` to `new` when `new` only merges the base into it.

    Review receipts carry when the base side touches no file the branch changed.
    The tests receipt carries only when the base brought in documentation alone.
    Returns the names carried; raises with the reason when nothing may carry.
    """
    reason = carry.carry_reason(cwd, base, old, new)
    if reason:
        raise ReceiptError(f"receipts do not carry: {reason}")
    keep_tests = carry.tests_carry(cwd, old, new)
    carried = []
    for name, receipt in read_receipts(slug, old, api=api).items():
        if receipt["state"] != "success" or (name == "tests" and not keep_tests):
            continue
        note = f"carried from {old[:9]}: {receipt['note']}"
        set_receipt(slug, new, name, "success", note, api=api)
        carried.append(name)
    return sorted(carried)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loop-receipt", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--repo", help="OWNER/REPO; default is the origin remote")
    sub = parser.add_subparsers(dest="cmd", required=True)
    put = sub.add_parser("set", help="record a receipt on a commit")
    put.add_argument("name")
    put.add_argument("--state", default="success", choices=STATES)
    put.add_argument(
        "--note", required=True, help="one line: who or what, and the result"
    )
    put.add_argument("--sha", default="HEAD")
    show = sub.add_parser("show", help="list the receipts on a commit")
    show.add_argument("--sha", default="HEAD")
    check = sub.add_parser("check", help="say whether a pull request may merge")
    check.add_argument("--pr", required=True, type=int)
    check.add_argument("--head", help="default is the pull request's own head")
    move = sub.add_parser("carry", help="carry receipts over a merge of the base")
    move.add_argument("--from", dest="old", required=True)
    move.add_argument("--to", dest="new", default="HEAD")
    move.add_argument("--base", default="main")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cwd = Path.cwd()
    try:
        slug = args.repo or repo_slug(cwd)
        if args.cmd == "set":
            sha = resolve_sha(cwd, args.sha)
            set_receipt(slug, sha, args.name, args.state, args.note)
            print(f"{PREFIX}{args.name} {args.state} on {sha}")
        elif args.cmd == "show":
            sha = resolve_sha(cwd, args.sha)
            for name, receipt in sorted(read_receipts(slug, sha).items()):
                print(f"{PREFIX}{name}\t{receipt['state']}\t{receipt['note']}")
        elif args.cmd == "check":
            head = args.head and resolve_sha(cwd, args.head)
            if not head:
                head = gh_api([f"repos/{slug}/pulls/{args.pr}"])["head"]["sha"]
            problems = check_pr(slug, args.pr, head, load_config())
            for problem in problems:
                print(f"NO: {problem}")
            if problems:
                return 3
            print(f"OK: pull request {args.pr} may merge at {head}")
        else:
            old, new = resolve_sha(cwd, args.old), resolve_sha(cwd, args.new)
            names = carry_receipts(cwd, slug, args.base, old, new)
            print(f"carried to {new}: {', '.join(names) or 'nothing'}")
    except ReceiptError as exc:
        print(f"loop-receipt: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
