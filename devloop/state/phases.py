"""Phase facts that more than one rule needs. No I/O and no imports from the rest of devloop.

S2 moves PHASES and TRANSITIONS here from slices.py; until then the headless table is an
argument, so this module never imports slices.py (that would be a cycle).
"""

ACTIVE_PHASES = (
    "FRAME",
    "PLAN",
    "DEVELOP",
    "SELF_CHECK",
    "VERIFY",
    "REVIEW",
    "REMEDIATE",
    "GATE",
    "DOCUMENT",
)
# Parks that only the owner may lift (the same tuple as slices.OWNER_PARKS, pinned by a test).
OWNER_PARKS = ("failed-twice",)
# A plan slice reviews a plan. It never builds, tests, gates or documents code.
PLAN_BAD_PHASES = ("DEVELOP", "SELF_CHECK", "VERIFY", "GATE", "DOCUMENT")
# A plan slice already in a bad phase may leave only through these.
PLAN_EXITS = ("PLAN", "REVIEW", "DONE", "PARKED")

_LIVE_ALL = {
    "REMEDIATE": {"REVIEW", "GATE"},
    "VERIFY": {"GATE"},
    "GATE": {"VERIFY", "REMEDIATE"},
    "FRAME": {"DEVELOP"},
}
_LIVE_PLAN = {
    "PLAN": {"REVIEW"},
    "REVIEW": {"REMEDIATE", "DONE"},
    "REMEDIATE": {"REVIEW"},
}


def kind_for_key(key: str) -> str:
    """`plan` when the slice id is `plan` or ends in `-plan` (`RUN-STREAM--plan`), else `build`."""
    slice_id = key.partition("--")[2]
    return "plan" if slice_id == "plan" or slice_id.endswith("-plan") else "build"


def live_moves(headless: dict, kind: str) -> dict:
    """The moves a live session really makes: the headless table plus the live additions,
    minus what a plan slice may never do. Returns a new table; the argument is not edited."""
    table = {frm: set(to) for frm, to in headless.items()}
    extra = [_LIVE_ALL] + ([_LIVE_PLAN] if kind == "plan" else [])
    for add in extra:
        for frm, to in add.items():
            table.setdefault(frm, set()).update(to)
    if kind == "plan":
        for frm in table:
            table[frm] -= set(PLAN_BAD_PHASES)
        for frm in PLAN_BAD_PHASES:
            table[frm] = set(PLAN_EXITS)  # not the inherited moves: only these exits
    return table
