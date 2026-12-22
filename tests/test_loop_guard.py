"""The guard's three merge rules, one test per way a step gets skipped."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from devloop import receipts
from hooks import loop_guard

SHA = "c" * 40
REPO = Path(__file__).resolve().parent.parent


def ok(*_):
    return []


def decide(command, *, worker=False, cwd=None, check=ok, config=None):
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
    if worker:
        event["agent_id"] = "agent-1"
    return loop_guard.decide(event, check=check, config=config or {})


def _git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "remote", "add", "origin", "https://github.com/acme/app.git")
    return tmp_path


# --- rule 0: issues go to the tracker repo --------------------------------------

TRACKED = {"tracker": "acme/private", "repos": [{"slug": "acme/app", "base": "main"}]}


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create --title t --body b",
        "gh issue create -R acme/app --title t --label needs-owner",
        "gh -R acme/app issue create --title t",
        "gh api repos/acme/app/issues -f title=t -f body=b",
        "gh api -X POST repos/acme/app/issues --input ticket.json",
    ],
)
def test_an_issue_outside_the_tracker_is_denied(command, repo):
    for worker in (False, True):
        reason = decide(command, cwd=str(repo), config=TRACKED, worker=worker)
        assert "gh issue create -R acme/private" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create -R acme/private --title t --label needs-owner",
        "gh issue create --repo=Acme/Private --title t",
        "gh api repos/acme/private/issues -f title=t",
        "gh issue list -R acme/app --label bug",
        "gh issue view 4 -R acme/app",
        "gh api repos/acme/app/issues",
        "gh api repos/acme/app/issues/4/comments",
        "gh pr create --draft --title t --body-file b.md",
    ],
)
def test_the_tracker_and_reads_pass(command, repo):
    assert decide(command, cwd=str(repo), config=TRACKED) is None


def test_without_a_tracker_issues_are_not_checked(repo):
    assert decide("gh issue create --title t", cwd=str(repo)) is None


def test_an_issue_with_no_repo_to_tell_is_denied():
    assert "tracker" in decide("gh issue create --title t", config=TRACKED)


# --- rule 1: nothing pushes to a base branch -----------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git push origin HEAD:main",
        "git push -u origin +feat:refs/heads/master",
        "git push --all",
        "git commit -m x && git push origin main",
        "cd /x; sudo git -c a=b push origin main",
        "bash -c 'git push origin main'",
        "git push -o ci.skip origin main",
    ],
)
def test_a_push_to_a_base_branch_is_denied(command):
    assert "base branch" in decide(command)


def test_a_bare_push_on_the_base_branch_is_denied(repo):
    assert "base branch" in decide("git push", cwd=str(repo))
    _git(repo, "checkout", "-q", "-b", "feat")
    assert decide("git push", cwd=str(repo)) is None
    assert "base branch" in decide(f"git -C {repo} push origin main", cwd="/")


@pytest.mark.parametrize(
    "command",
    [
        "git push origin feat/a-4",
        "git push -u origin HEAD",
        "git commit -m 'then git push origin main'",
        "rg 'gh pr merge' docs/",
        "echo done; ls",
    ],
)
def test_ordinary_commands_pass(command):
    assert decide(command) is None
    assert decide(command, worker=True) is None


def test_a_configured_base_is_protected():
    config = {"repos": [{"slug": "acme/app", "base": "develop"}]}
    assert "base branch" in decide("git push origin develop", config=config)


# --- rule 2: a subagent never merges --------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr merge 5 --squash --match-head-commit {SHA}",
        "gh -R acme/app pr merge 5",
        "env GH_TOKEN=x gh pr merge 5",
        "gh api -X PUT repos/acme/app/pulls/5/merge",
        "gh api graphql -f query='mutation { mergePullRequest }'",
        "git push origin row/A-4",
        f"gh api repos/acme/app/statuses/{SHA} -f state=success -f context=loop/review-dennis",
        "loop-receipt set review-dennis --note GO",
        "python3 bin/loop-receipt set owner --note ok",
        "loop-receipt carry --from abc",
    ],
)
def test_a_subagent_cannot_merge_or_record_a_review(command):
    assert decide(command, worker=True) is not None


def test_green_receipts_do_not_let_a_subagent_merge():
    command = f"gh pr merge 5 -R acme/app --squash --match-head-commit {SHA}"
    assert decide(command) is None
    assert "only the orchestrator merges" in decide(command, worker=True)


def test_a_subagent_records_its_tests_and_pushes_its_branch():
    assert (
        decide("loop-receipt set tests --note 'near tests green'", worker=True) is None
    )
    assert decide("loop-receipt show", worker=True) is None
    assert decide("git push origin feat/a-4-parser", worker=True) is None


def test_the_orchestrator_updates_an_integration_branch():
    assert decide("git push origin row/A-4") is None
    assert decide("loop-receipt set review-dennis --note GO") is None


def test_the_merge_api_is_denied_for_everyone():
    assert "not the API" in decide("gh api -X PUT repos/acme/app/pulls/5/merge")


# --- rule 3: the orchestrator merges only on green receipts ---------------------


def test_a_merge_on_green_receipts_passes(repo):
    seen = []

    def check(slug, number, head, config):
        seen.append((slug, number, head))
        return []

    command = f"gh pr merge 5 --squash --match-head-commit {SHA}"
    assert decide(command, cwd=str(repo), check=check) is None
    assert seen == [("acme/app", 5, SHA)]


def test_the_repo_flag_and_a_url_name_the_pull_request():
    seen = []
    url = "https://github.com/acme/app/pull/12"
    command = f"gh pr merge {url} -R acme/app --auto --squash --match-head-commit {SHA}"
    assert decide(command, check=lambda *a: seen.append(a[:3]) or []) is None
    assert seen == [("acme/app", 12, SHA)]


def test_a_repo_the_config_does_not_name_merges_freely(repo):
    def check(*_):
        return ["would block"]

    command = f"gh pr merge 5 --squash --match-head-commit {SHA}"
    other = {"repos": [{"slug": "acme/other", "base": "main"}]}
    named = {"repos": [{"slug": "acme/app", "base": "main"}]}
    assert decide(command, cwd=str(repo), check=check, config=other) is None
    assert "would block" in decide(command, cwd=str(repo), check=check, config=named)


def test_missing_receipts_deny_with_the_reason(repo):
    def check(*_):
        return ["loop/review-codex is missing on ccccccccc (R1)"]

    reason = decide(
        f"gh pr merge 5 --match-head-commit {SHA}", cwd=str(repo), check=check
    )
    assert "loop/review-codex is missing" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 5 --squash",
        "gh pr merge 5 --match-head-commit abc123",
        f"gh pr merge --match-head-commit {SHA}",
        f"gh pr merge my-branch --match-head-commit {SHA}",
    ],
)
def test_a_merge_must_name_the_number_and_the_full_head(command, repo):
    assert "FULL_SHA" in decide(command, cwd=str(repo))


def test_a_merge_runs_by_itself(repo):
    command = f"gh pr ready 5 && gh pr merge 5 --match-head-commit {SHA}"
    assert "by itself" in decide(command, cwd=str(repo))


def test_admin_merge_is_denied(repo):
    command = f"gh pr merge 5 --admin --match-head-commit {SHA}"
    assert "--admin" in decide(command, cwd=str(repo))


def test_a_failed_lookup_denies_the_merge(repo):
    def check(*_):
        raise receipts.ReceiptError("gh did not run")

    reason = decide(
        f"gh pr merge 5 --match-head-commit {SHA}", cwd=str(repo), check=check
    )
    assert "nothing was merged" in reason


def test_an_unparsable_push_is_denied_and_other_noise_is_not():
    assert "parsed" in decide("git push origin 'main")
    assert decide("echo 'unbalanced") is None


# --- through the wrapper, the way hooks.json runs it ----------------------------


def _hook(event, tmp_path):
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(REPO),
        "DEVLOOP_PROJECT": str(tmp_path / "none"),
    }
    return subprocess.run(
        ["bash", str(REPO / "hooks" / "run-hook.sh"), "loop_guard"],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_the_hook_prints_a_deny_decision(tmp_path):
    event = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
    out = _hook(event, tmp_path)
    decision = json.loads(out.stdout)["hookSpecificOutput"]
    assert out.returncode == 0 and decision["permissionDecision"] == "deny"


def test_the_hook_is_silent_on_an_allowed_call(tmp_path):
    for event in (
        {"tool_name": "Bash", "tool_input": {"command": "git status"}},
        {"tool_name": "Read", "tool_input": {}},
    ):
        out = _hook(event, tmp_path)
        assert out.returncode == 0 and out.stdout.strip() == ""


def test_a_broken_project_config_denies_a_push(tmp_path):
    bad = tmp_path / "project.json"
    bad.write_text("{not json")
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO), "DEVLOOP_PROJECT": str(bad)}
    event = {"tool_name": "Bash", "tool_input": {"command": "git push origin feat"}}
    out = subprocess.run(
        ["bash", str(REPO / "hooks" / "run-hook.sh"), "loop_guard"],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert "project config" in out.stdout
