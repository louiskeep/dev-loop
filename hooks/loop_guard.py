"""PreToolUse hook on Bash: the tracker rule and the loop's three merge rules.

0. With a `tracker` repo configured, issues are filed only there.
1. Nothing pushes to a base branch. Work lands through a pull request.
2. A subagent never merges, never pushes an integration branch, and records only
   the `tests` receipt. The orchestrator owns reviews and merges.
3. The orchestrator merges with `gh pr merge N --match-head-commit SHA`, run by
   itself, and only when the receipts the risk label requires are green on SHA.

Threat model: one trusted operator and their agents. This stops a step skipped by
accident or under pressure. It does not chase obfuscation (aliases, interpreter
wrappers beyond `sh -c`); server-side branch protection is the real wall.

The executable of each shell segment decides, so a commit message or a search
term may say "merge". A command that cannot be parsed is denied only when its
text names a push or a merge.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from devloop import receipts

_SEPARATORS = {";", "&", "|", "(", ")", "\n", "`"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_SKIP_ONE = {"env", "sudo", "command", "exec", "nohup", "time", "xargs"}
_ASSIGN = re.compile(r"[A-Za-z_]\w*=.*")
_MERGE_API = re.compile(
    r"pulls/\d+/merge\b|/merges\b|git/refs|mergepullrequest|enablepullrequestautomerge",
    re.IGNORECASE,
)
_ISSUES_API = re.compile(r"repos/([\w.-]+/[\w.-]+)/issues/?(?:\s|$)")
_WRITE_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input", "-X", "--method")
_RISKY_TEXT = re.compile(r"\bgit\b.*\bpush\b|\bgh\b.*\bmerge\b|loop-receipt", re.DOTALL)
_GH_VALUE_FLAGS = {"-R", "--repo", "--hostname"}
_PUSH_VALUE_FLAGS = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
_GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
_MERGE_VALUE_FLAGS = {
    "--match-head-commit",
    "-t",
    "--subject",
    "-b",
    "--body",
    "-F",
    "--body-file",
    "-A",
    "--author-email",
}
# A pull request is named by its number or its URL. A branch name is refused:
# the receipts are checked for one numbered pull request.
_PR_REF = re.compile(r"(\d+)|https://\S+/pull/(\d+)/?")


def segments(command: str) -> list[list[str]]:
    """The command split into one token list per simple command."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n`")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    out: list[list[str]] = [[]]
    for token in lexer:
        if token and set(token) <= _SEPARATORS:
            out.append([])
        else:
            out[-1].append(token)
    return [s for s in out if s]


def _unwrap(tokens: list[str]) -> list[list[str]]:
    """Drop `VAR=x`, `env`, `sudo` and the like; open `sh -c` and `eval` scripts."""
    i = 0
    while i < len(tokens):
        word = tokens[i]
        if _ASSIGN.fullmatch(word) or word in _SKIP_ONE or word.startswith("-"):
            i += 1
        elif word == "timeout":
            i += 2
        else:
            break
    rest = tokens[i:]
    if not rest:
        return []
    exe = os.path.basename(rest[0])
    if exe.startswith("python") and len(rest) > 1 and not rest[1].startswith("-"):
        rest = rest[1:]
        exe = os.path.basename(rest[0])
    if exe in _SHELLS and "-c" in rest:
        script = rest[rest.index("-c") + 1 : rest.index("-c") + 2]
        return [t for s in segments(script[0]) for t in _unwrap(s)] if script else []
    if exe == "eval":
        return [t for s in segments(" ".join(rest[1:])) for t in _unwrap(s)]
    return [[exe, *rest[1:]]]


def _positional(args: list[str], value_flags: set[str]) -> list[str]:
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in value_flags:
            skip = True
        elif not arg.startswith("-"):
            out.append(arg)
    return out


def _flag_value(args: list[str], *names: str) -> str | None:
    for i, arg in enumerate(args):
        for name in names:
            if arg == name:
                return args[i + 1] if i + 1 < len(args) else None
            if arg.startswith(name + "="):
                return arg.split("=", 1)[1]
    return None


def _current_branch(cwd) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), "symbolic-ref", "--short", "-q", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def push_targets(args: list[str], cwd) -> list[str]:
    """The remote branches a `git push` writes. `*` stands for every branch."""
    if any(a in ("--all", "--mirror") for a in args):
        return ["*"]
    positional = _positional(args, _PUSH_VALUE_FLAGS)
    current = _current_branch(cwd) if cwd else None
    if len(positional) <= 1:
        return [current] if current else []
    out = []
    for spec in positional[1:]:
        spec = spec.lstrip("+")
        dst = spec.split(":", 1)[1] if ":" in spec else spec
        dst = dst.removeprefix("refs/heads/")
        if dst in ("HEAD", "@"):
            dst = "" if ":" in spec else (current or "")
        if dst:
            out.append(dst)
    return out


def _git_push(tokens: list[str], cwd):
    """(push args, repo dir) when the segment is a `git push`, else None."""
    i, repo = 1, cwd
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] == "-C" and i + 1 < len(tokens):
            repo = Path(cwd or ".") / tokens[i + 1]
        i += 2 if tokens[i] in _GIT_VALUE_FLAGS else 1
    if i < len(tokens) and tokens[i] == "push":
        return tokens[i + 1 :], repo
    return None


def _merge_problem(args: list[str], cwd, config, check) -> str | None:
    """Why this `gh pr merge` may not run, for the orchestrator."""
    if "--admin" in args:
        return "--admin skips branch protection; merge without it"
    rest = _positional(args, _GH_VALUE_FLAGS | _MERGE_VALUE_FLAGS)
    number = next((_PR_REF.fullmatch(a) for a in rest[2:3]), None)
    head = _flag_value(args, "--match-head-commit")
    if not number or not head or not re.fullmatch(r"[0-9a-f]{40}", head):
        return "merge with `gh pr merge N --squash --match-head-commit FULL_SHA`"
    try:
        slug = _flag_value(args, "-R", "--repo") or receipts.repo_slug(cwd)
        if not receipts.governed(config, slug):
            return None
        problems = check(slug, int(number.group(1) or number.group(2)), head, config)
    except receipts.ReceiptError as exc:
        return f"could not read the receipts ({exc}); nothing was merged"
    if problems:
        return "the merge is not ready: " + "; ".join(problems)
    return None


def _issue_leak(words, args, cwd, tracker) -> str | None:
    """Why this `gh` call would file an issue outside the tracker repo, if it would.

    Tickets, owner questions and deferred findings are private. A code repo can be
    public, so an issue filed there by habit is a leak.
    """
    if words[:2] == ["issue", "create"]:
        target = _flag_value(args, "-R", "--repo")
        if not target:
            try:
                target = receipts.repo_slug(cwd)
            except receipts.ReceiptError:
                target = None
    elif words[:1] == ["api"] and any(a.startswith(_WRITE_FLAGS) for a in args):
        match = _ISSUES_API.search(" ".join(args) + " ")
        if not match:
            return None
        target = match.group(1)
    else:
        return None
    if target and target.lower() == tracker.lower():
        return None
    return f"file issues in the tracker repo: `gh issue create -R {tracker}`"


def decide(
    event: dict, *, check=receipts.check_pr, config: dict | None = None
) -> str | None:
    """The reason to deny this Bash call, or None to let it through."""
    command = (event.get("tool_input") or {}).get("command") or ""
    cwd = event.get("cwd")
    worker = bool(event.get("agent_id") or os.environ.get("DEVLOOP_WORKER"))
    try:
        parsed = [t for s in segments(command) for t in _unwrap(s)]
    except ValueError:
        if _RISKY_TEXT.search(command):
            return "this command could not be parsed; run the push or merge by itself"
        return None
    if not any(t[0] in ("git", "gh", "loop-receipt") for t in parsed):
        return None
    cfg = receipts.load_config() if config is None else config
    bases = receipts.base_branches(cfg)
    prefix = cfg.get("integration_prefix", "row/")
    tracker = cfg.get("tracker")
    for tokens in parsed:
        exe, args = tokens[0], tokens[1:]
        if exe == "git" and (push := _git_push(tokens, cwd)):
            targets = push_targets(*push)
            if "*" in targets or bases & set(targets):
                return "nothing pushes to a base branch; open a pull request"
            if worker and any(t.startswith(prefix) for t in targets):
                return "only the orchestrator updates an integration branch"
        elif exe == "gh":
            words = _positional(args, _GH_VALUE_FLAGS)
            if tracker and (reason := _issue_leak(words, args, cwd, tracker)):
                return reason
            if words[:1] == ["api"]:
                text = " ".join(args)
                if _MERGE_API.search(text):
                    return "merge with `gh pr merge`, not the API"
                if worker and "/statuses/" in text:
                    return "record a receipt with `loop-receipt set tests`"
            elif words[:2] == ["pr", "merge"]:
                if worker:
                    return (
                        "only the orchestrator merges; push your branch and hand back"
                    )
                if len(parsed) != 1:
                    return "run `gh pr merge` as a command by itself"
                if reason := _merge_problem(args, cwd, cfg, check):
                    return reason
        elif exe == "loop-receipt" and worker:
            words = _positional(args, {"--repo", "--state", "--note", "--sha"})
            if words[:1] == ["carry"] or (
                words[:1] == ["set"] and words[1:2] != ["tests"]
            ):
                return "a runner records only the tests receipt"
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if event.get("tool_name") != "Bash":
        return 0
    try:
        reason = decide(event)
    except receipts.ReceiptError as exc:
        reason = f"{exc}; fix the project config first"
    if reason:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": f"dev-loop: {reason}",
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
