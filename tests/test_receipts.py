"""check_pr is the one merge decision: these pin what it requires and why."""

import json

import pytest

from devloop import receipts

SLUG = "o/r"
HEAD = "a" * 40
OTHER = "b" * 40


class FakeGitHub:
    def __init__(self, *, labels=("risk:R1",), base="main", head=HEAD, state="open"):
        self.pr = {
            "state": state,
            "head": {"sha": head},
            "base": {"ref": base},
            "labels": [{"name": n} for n in labels],
        }
        self.statuses = {}
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        path = args[0]
        if "/pulls/" in path:
            return self.pr
        if "/statuses/" in path:
            fields = dict(a.split("=", 1) for a in args[2::2])
            self.statuses.setdefault(path.rsplit("/", 1)[1], []).insert(0, fields)
            return {}
        return self.statuses.get(path.split("/commits/")[1].split("/")[0], [])

    def give(self, sha, *names, state="success"):
        for name in names:
            receipts.set_receipt(SLUG, sha, name, state, "note", api=self)


def check(gh, head=HEAD, config=None):
    return receipts.check_pr(SLUG, 7, head, config or {}, api=gh)


def test_r1_needs_tests_and_one_review():
    gh = FakeGitHub()
    assert len(check(gh)) == 2
    gh.give(HEAD, "tests")
    assert check(gh) == ["loop/review-codex is missing on aaaaaaaaa (R1)"]
    gh.give(HEAD, "review-codex")
    assert check(gh) == []


def test_r2_needs_both_reviewers():
    gh = FakeGitHub(labels=("risk:R2",))
    gh.give(HEAD, "tests", "review-codex")
    assert check(gh) == ["loop/review-dennis is missing on aaaaaaaaa (R2)"]


def test_r3_needs_the_owner():
    gh = FakeGitHub(labels=("risk:R3",))
    gh.give(HEAD, "tests", "review-codex", "review-dennis")
    assert check(gh) == ["loop/owner is missing on aaaaaaaaa (R3)"]


def test_receipts_on_an_older_commit_do_not_count():
    gh = FakeGitHub()
    gh.give(OTHER, "tests", "review-codex")
    assert len(check(gh)) == 2


def test_a_later_failure_replaces_an_earlier_success():
    gh = FakeGitHub()
    gh.give(HEAD, "tests", "review-codex")
    gh.give(HEAD, "review-codex", state="failure")
    assert check(gh) == ["loop/review-codex is failure on aaaaaaaaa (R1)"]


def test_the_named_head_must_be_the_pull_request_head():
    gh = FakeGitHub()
    gh.give(HEAD, "tests", "review-codex")
    assert check(gh, head=OTHER) == [
        "the pull request head is aaaaaaaaa, not bbbbbbbbb"
    ]


def test_no_risk_label_blocks():
    gh = FakeGitHub(labels=("bug",))
    gh.give(HEAD, "tests", "review-codex", "review-dennis", "owner")
    assert "no risk label" in check(gh)[0]


def test_two_risk_labels_mean_the_higher_one():
    assert receipts.risk_of(["risk:R1", "risk:R2", "docs"]) == "R2"
    assert receipts.risk_of(["risk:R9", "risk"]) is None


def test_a_merge_into_an_integration_branch_needs_no_receipts():
    gh = FakeGitHub(base="row/A-4", labels=())
    assert check(gh) == []


def test_a_configured_base_branch_is_gated():
    gh = FakeGitHub(base="develop")
    assert check(gh, config={"repos": [{"slug": SLUG, "base": "develop"}]}) != []


def test_a_closed_pull_request_does_not_merge():
    assert "not open" in check(FakeGitHub(state="closed"))[0]


def test_config_can_change_the_gates_for_a_risk():
    gh = FakeGitHub()
    gh.give(HEAD, "tests")
    assert check(gh, config={"gates": {"R1": ["tests"]}}) == []
    assert check(gh, config={"gates": {"R1": []}}) == []


@pytest.mark.parametrize(
    ("name", "state", "sha"),
    [
        ("Review", "success", HEAD),
        ("tests", "green", HEAD),
        ("tests", "success", "abc123"),
    ],
)
def test_a_bad_receipt_is_refused_before_any_call(name, state, sha):
    gh = FakeGitHub()
    with pytest.raises(receipts.ReceiptError):
        receipts.set_receipt(SLUG, sha, name, state, "n", api=gh)
    assert gh.calls == []


def test_a_long_note_is_cut_to_the_github_limit():
    gh = FakeGitHub()
    receipts.set_receipt(SLUG, HEAD, "tests", "success", "x" * 500, api=gh)
    assert len(gh.statuses[HEAD][0]["description"]) == 140


def test_other_tools_statuses_are_not_receipts():
    gh = FakeGitHub()
    gh.statuses[HEAD] = [{"context": "ci/build", "state": "success", "description": ""}]
    assert receipts.read_receipts(SLUG, HEAD, api=gh) == {}


def test_a_broken_config_is_an_error_not_the_defaults(tmp_path):
    bad = tmp_path / "project.json"
    bad.write_text("{not json")
    with pytest.raises(receipts.ReceiptError):
        receipts.load_config(bad)
    assert receipts.load_config(tmp_path / "absent.json") == {}
    bad.write_text(json.dumps({"gates": {"R0": []}}))
    assert receipts.load_config(bad) == {"gates": {"R0": []}}
