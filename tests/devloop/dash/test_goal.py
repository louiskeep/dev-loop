"""The top bar's goal: rows left, counted from the roadmap group tables at a git ref."""

import subprocess

from devloop.dash import roadmap

TABLE = """# Run

## 1.0

| # | Item | Repo | State | After |
|---|---|---|---|---|
| 58 | scratch | engine | PARTLY MERGED. more | - |
| 59 | publish | engine | CLOSED (engine #1) | - |
| 61 | deliver | cli | NOT STARTED | - |

## Later

| # | Item | Repo | State | After |
|---|---|---|---|---|
| 90 | later | cli | NOT STARTED | - |
"""


def test_count_section_counts_only_the_named_section():
    assert roadmap.count_section(TABLE, "1.0") == (2, 3)
    assert roadmap.count_section(TABLE, "Later") == (1, 1)
    assert roadmap.count_section(TABLE, "1.1") == (0, 0)


def test_count_section_finds_state_by_header():
    text = "## 1.0\n\n| # | State | Item |\n|---|---|---|\n| 1 | CLOSED | a |\n| 2 | open | b |\n"
    assert roadmap.count_section(text, "1.0") == (1, 2)


def _repo(tmp_path, text):
    r = tmp_path / "repo"
    (r / "docs/roadmap/groups").mkdir(parents=True)
    (r / "docs/roadmap/groups/run.md").write_text(text)
    for cmd in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", "-C", str(r), *cmd], check=True)
    return r


def test_goal_reads_the_ref_not_the_working_tree(tmp_path):
    r = _repo(tmp_path, TABLE)
    (r / "docs/roadmap/groups/run.md").write_text(
        "## 1.0\n"
    )  # uncommitted edit is ignored
    cfg = {
        "roadmap": {"path": str(r / "docs/ROADMAP.md")},
        "goal": {"title": "V1 complete", "section": "1.0", "ref": "HEAD"},
    }
    assert roadmap.goal(cfg) == {"title": "V1 complete", "left": 2, "total": 3}


def test_no_goal_configured_is_none():
    assert roadmap.goal({"roadmap": {"path": "/x/docs/ROADMAP.md"}}) is None


def test_bad_ref_raises_oserror(tmp_path):
    r = _repo(tmp_path, TABLE)
    cfg = {
        "roadmap": {"path": str(r / "docs/ROADMAP.md")},
        "goal": {"title": "V1", "section": "1.0", "ref": "no-such-ref"},
    }
    try:
        roadmap.goal(cfg)
    except OSError:
        pass
    else:
        raise AssertionError("expected OSError")


# --- DASH-GOAL: bugs B1 to B4 --------------------------------------------------------

import json  # noqa: E402

import pytest  # noqa: E402
from dash_fixture import call  # noqa: E402

from devloop.dash import view, words  # noqa: E402


def _goal_cfg(r, **goal):
    return {
        "roadmap": {"path": str(r / "docs/ROADMAP.md")},
        "goal": {"ref": "HEAD", **goal},
    }


def test_goal_title_with_commit_id_and_double_space_renders(
    tmp_path, proj, dash, cfg_edit, srv
):
    r = _repo(tmp_path, TABLE)
    cfg_edit(
        lambda c: c.update(
            goal={
                "title": "Ship  V1 at 1a2b3c4d5e",
                "section": "1.0",
                "repo": str(r),
                "ref": "HEAD",
            }
        )
    )
    v = view.build_view(proj, proc="/nonexistent-proc")
    assert v["kpi"]["goal_title"] == "Ship V1 at [ref]"
    assert call(srv, "/")[0] == 200
    status, _h, body = call(srv, "/api/state")
    assert status == 200
    assert json.loads(body)["kpi"]["goal_title"] == "Ship V1 at [ref]"


BAD_GOALS = [
    {"title": "V1", "repo": "R", "ref": "HEAD"},  # no section
    {"section": "1.0", "repo": "R", "ref": "HEAD"},  # no title
    {"title": 5, "section": "1.0", "repo": "R", "ref": "HEAD"},  # numeric title
    "V1",
    ["V1"],
    {},
]


@pytest.mark.parametrize("bad", range(len(BAD_GOALS)))
def test_goal_without_section_marks_source_damaged(bad, tmp_path, proj, dash, cfg_edit):
    r = _repo(tmp_path, TABLE)
    g = BAD_GOALS[bad]
    if isinstance(g, dict):
        g = {k: (str(r) if v == "R" else v) for k, v in g.items()}
    cfg = {"roadmap": {"path": str(r / "docs/ROADMAP.md")}, "goal": g}
    with pytest.raises(ValueError):
        roadmap.goal(cfg)
    cfg_edit(lambda c: c.update(goal=g))
    v = view.build_view(proj, proc="/nonexistent-proc")
    assert words.FILES["roadmap-goal"] in [s["label"] for s in v["sources"]]
    assert not v["kpi"]["goal_title"]


def test_goal_with_shallow_roadmap_path_is_damaged_not_500(proj, dash, cfg_edit):
    g = {"title": "V1", "section": "1.0"}
    with pytest.raises(ValueError):
        roadmap.goal({"roadmap": {"path": "ROADMAP.md"}, "goal": g})
    cfg_edit(
        lambda c: (
            c.update(goal=g),
            c.setdefault("roadmap", {}).update(path="ROADMAP.md"),
        )
    )
    v = view.build_view(proj, proc="/nonexistent-proc")
    assert words.FILES["roadmap-goal"] in [s["label"] for s in v["sources"]]


def test_absent_goal_is_not_a_damaged_source(proj, dash):
    v = view.build_view(proj, proc="/nonexistent-proc")
    assert words.FILES["roadmap-goal"] not in [s["label"] for s in v["sources"]]


def test_goal_counts_group_file_with_space_in_name(tmp_path):
    r = _repo(tmp_path, TABLE)
    (r / "docs/roadmap/groups/run two.md").write_text(TABLE)
    for cmd in (
        ["add", "."],
        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "y"],
    ):
        subprocess.run(["git", "-C", str(r), *cmd], check=True)
    got = roadmap.goal(_goal_cfg(r, title="V1", section="1.0"))
    assert (got["left"], got["total"]) == (4, 6)


def test_count_section_reads_each_tables_state_column():
    text = (
        "## 1.0\n\n"
        "| # | Item | Repo | State |\n|---|---|---|---|\n"
        "| 1 | a | x | CLOSED |\n| 2 | b | x | open |\n\n"
        "| # | State | Item |\n|---|---|---|\n"
        "| 3 | open | CLOSED thing |\n| 4 | CLOSED | z |\n"
    )
    assert roadmap.count_section(text, "1.0") == (2, 4)
