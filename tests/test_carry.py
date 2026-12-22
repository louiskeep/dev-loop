"""Receipts survive a base-only merge into the head, and nothing else."""

import pytest
from gitfix import Fix, git

from devloop import carry, receipts


@pytest.fixture
def fx(tmp_path):
    return Fix(tmp_path)


def _feature(fx):
    """A branch with one commit that changes `own.txt`."""
    fx.branch("feat")
    fx.write("own.txt", "x")
    return fx.commit("slice work")


class FakeGitHub:
    """Commit statuses in memory, newest first, as the API lists them."""

    def __init__(self):
        self.statuses = {}

    def __call__(self, args):
        path = args[0]
        if "/statuses/" in path:
            fields = dict(a.split("=", 1) for a in args[2::2])
            self.statuses.setdefault(path.rsplit("/", 1)[1], []).insert(0, fields)
            return {}
        sha = path.split("/commits/")[1].split("/")[0]
        return self.statuses.get(sha, [])


def test_disjoint_main_merge_carries(fx):
    old = _feature(fx)
    fx.advance_main("other.txt")
    new = fx.merge_main()
    assert carry.carry_reason(fx.path, "main", old, new) is None


def test_main_touching_a_slice_file_does_not_carry(fx):
    fx.branch("feat")
    fx.edit_top()
    old = fx.commit("slice edits shared.txt")
    fx.advance_main_bottom()
    new = fx.merge_main()
    assert "slice file" in carry.carry_reason(fx.path, "main", old, new)


def test_merge_with_an_extra_edit_does_not_carry(fx):
    old = _feature(fx)
    fx.advance_main("other.txt")
    git(fx.path, "merge", "-q", "--no-edit", "--no-commit", "main")
    fx.write("sneaky.txt", "not part of either side")
    git(fx.path, "add", "-A")
    git(fx.path, "commit", "-q", "--no-edit")
    new = fx.sha()
    assert "more than a clean merge" in carry.carry_reason(fx.path, "main", old, new)


def test_non_merge_head_change_does_not_carry(fx):
    old = _feature(fx)
    fx.write("more.txt", "y")
    new = fx.commit("more work")
    assert "not a merge" in carry.carry_reason(fx.path, "main", old, new)


def test_second_parent_off_base_does_not_carry(fx):
    old = _feature(fx)
    fx.branch("side", "main")
    fx.write("side.txt", "s")
    fx.commit("side work")
    fx.checkout("feat")
    git(fx.path, "merge", "-q", "--no-edit", "side")
    new = fx.sha()
    assert "not on the base" in carry.carry_reason(fx.path, "main", old, new)


def test_unpushed_main_commit_is_not_base(fx):
    old = _feature(fx)
    fx.checkout("main")
    fx.write("local.txt", "l")
    fx.commit("local main, never pushed")
    fx.checkout("feat")
    git(fx.path, "merge", "-q", "--no-edit", "main")
    new = fx.sha()
    assert carry.carry_reason(fx.path, "main", old, new) is not None


def test_first_parent_must_be_the_old_head(fx):
    _feature(fx)
    fx.advance_main("other.txt")
    old = fx.sha()
    fx.write("again.txt", "z")
    fx.commit("moves on")
    fx.advance_main("other2.txt")
    new = fx.merge_main()
    assert "not a merge" in carry.carry_reason(fx.path, "main", old, new)


def test_a_stale_tracking_ref_is_not_the_base(fx):
    """With a narrow refspec origin/main can name an abandoned tip; the fetch decides."""
    old = _feature(fx)
    fx.branch("ghost")
    fx.write("notes.md", "gone")
    ghost = fx.commit("abandoned main tip")
    git(fx.path, "update-ref", "refs/remotes/origin/main", ghost)
    git(fx.path, "config", "remote.origin.fetch", "+refs/heads/x:refs/remotes/origin/x")
    fx.checkout("feat")
    git(fx.path, "merge", "-q", "--no-edit", "ghost")
    new = fx.sha()
    assert "not on the base" in carry.carry_reason(fx.path, "main", old, new)


def test_docs_only_diff_is_docs_only(fx):
    fx.branch("docs")
    fx.write("docs/guide.md", "words")
    head = fx.commit("docs work")
    assert carry.docs_only(fx.path, "main", head) is True
    fx.write("src.py", "x = 1")
    assert carry.docs_only(fx.path, "main", fx.commit("code too")) is False


# --- receipts over the merge ---------------------------------------------------


def _receipts_on(gh, sha):
    return {
        n: r["state"] for n, r in receipts.read_receipts("o/r", sha, api=gh).items()
    }


def test_code_from_base_carries_reviews_but_not_tests(fx):
    gh = FakeGitHub()
    old = _feature(fx)
    receipts.set_receipt("o/r", old, "tests", "success", "near tests green", api=gh)
    receipts.set_receipt("o/r", old, "review-codex", "success", "GO", api=gh)
    fx.advance_main("other.py")
    new = fx.merge_main()
    assert receipts.carry_receipts(fx.path, "o/r", "main", old, new, api=gh) == [
        "review-codex"
    ]
    assert _receipts_on(gh, new) == {"review-codex": "success"}


def test_docs_from_base_carry_tests_too(fx):
    gh = FakeGitHub()
    old = _feature(fx)
    receipts.set_receipt("o/r", old, "tests", "success", "near tests green", api=gh)
    receipts.set_receipt("o/r", old, "review-codex", "failure", "NO-GO", api=gh)
    fx.advance_main("notes.md")
    new = fx.merge_main()
    assert receipts.carry_receipts(fx.path, "o/r", "main", old, new, api=gh) == [
        "tests"
    ]
    assert "carried from" in receipts.read_receipts("o/r", new, api=gh)["tests"]["note"]


def test_a_new_commit_carries_nothing(fx):
    gh = FakeGitHub()
    old = _feature(fx)
    receipts.set_receipt("o/r", old, "review-codex", "success", "GO", api=gh)
    fx.write("more.txt", "y")
    new = fx.commit("a fix after the review")
    with pytest.raises(receipts.ReceiptError, match="not a merge"):
        receipts.carry_receipts(fx.path, "o/r", "main", old, new, api=gh)
    assert _receipts_on(gh, new) == {}
