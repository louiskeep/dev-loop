"""The tick: lock, collect, snapshot, skip or call the model, render, post."""

import datetime
import fcntl
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

from . import notes, runs, slices, snapshot, status, store
from . import project as projmod
from .caps import detect_cap, utc_now

MAX_BACK_TO_BACK = 3
SKIP_WINDOW_S = 7200
MODEL_TIMEOUT_S = 1800
ALERT_EVERY_S = 6 * 3600
TICKLINE = re.compile(r"^TICKLINE:\s*(.+)$", re.MULTILINE)


class TickEventError(Exception):
    """The tick started but its `tick-requested` event could not be written."""


def running(project, proc="/proc") -> bool:
    """True while a tick holds `tick.lock`. Reads only: it stats the file and looks for
    its device and inode among the FLOCK entries of `/proc/locks`. It never opens or locks
    the file, so asking cannot create state or make an arriving tick defer."""
    try:
        st = os.stat(store.state_path(project) / "tick.lock")
        text = (Path(proc) / "locks").read_text()
    except OSError:
        return False
    ident = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
    for line in text.splitlines():
        fields = line.split()
        if "FLOCK" in fields and ident in fields and "->" not in fields:
            return True
    return False


def spawn_detached(project, via, *, on_started=None) -> None:
    """Start `devloop-tick PROJECT` in its own session, its output appended to cron.log.

    Raises OSError when the process cannot start. `on_started` runs right after the start,
    before the event is written; a failed event write raises TickEventError (only for the
    dashboard, which records `tick-requested`).
    """
    exe = store.bin_dir() / "devloop-tick"
    env = dict(os.environ, DEVLOOP_HEADLESS="1", DEVLOOP_LIB=str(store.package_root()))
    with open(store.state_dir(project) / "cron.log", "ab") as log:
        subprocess.Popen(
            [str(exe), project],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            close_fds=True,
            env=env,
        )
    if on_started is not None:
        on_started()
    if via == "dashboard":
        try:
            store.append_event(project, "tick-requested", via=via)
        except Exception:  # noqa: BLE001  the tick is running; only its record failed
            raise TickEventError("tick started, event not recorded") from None


def _state_file(project):
    return store.state_dir(project) / "tick-state.json"


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def build_prompt(project, snapshot_md) -> str:
    """Generic tick prompt, the playbook, the project's docs, intent, roadmap, snapshot."""
    cfg = projmod.load_project(project)
    skill = store.skill_dir()
    parts = [_read_text(skill / "TICK.md"), _read_text(skill / "PLAYBOOK.md")]
    for key in ("tick_doc", "playbook_doc"):
        if cfg.get(key):
            parts.append(_read_text(cfg[key]))
    parts.append(f"## Project intent\n\n{cfg['intent']}")
    parts.append(
        f"## Roadmap (section {cfg['roadmap']['section']}, row prefix "
        f"{cfg['roadmap']['row_id']})\n\n{_read_text(cfg['roadmap']['path'])[:30000]}"
    )
    parts.append(f"# Snapshot\n\n{snapshot_md}")
    return "\n\n".join(p for p in parts if p)


def _alert(project, reason, text):
    """One alert per distinct reason per six hours."""
    path = store.state_dir(project) / "alerts.json"
    with store.locked(path):
        sent = store.read_json(path)
        last = sent.get(reason)
        if (
            last
            and (utc_now() - datetime.datetime.fromisoformat(last)).total_seconds()
            < ALERT_EVERY_S
        ):
            return
        sent[reason] = store.now_iso()
        store.write_json(path, sent)
    notes.notify(project, text)


def _model_call(project, cfg, prompt):
    argv = [
        "timeout",
        str(MODEL_TIMEOUT_S),
        "claude",
        "-p",
        *projmod.mcp_args(cfg, "tick"),
        "--model",
        cfg["models"]["tick"],
        "--permission-mode",
        "auto",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    env = dict(
        os.environ,
        DEVLOOP_HEADLESS="1",
        DEVLOOP_PROJECT=project,
        DEVLOOP_TICK_ID=secrets.token_hex(8),
        DEVLOOP_BASE_BRANCHES=projmod.base_branches(projmod.load_project(project)),
    )
    try:
        r = subprocess.run(
            argv,
            input=prompt,
            capture_output=True,
            text=True,
            env=env,
            timeout=MODEL_TIMEOUT_S + 60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _final_text(output) -> str:
    final = ""
    for line in output.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "result":
            final = str(ev.get("result", ""))
    return final or output


def _run_model(project, cfg, md) -> str:
    rc, output = _model_call(project, cfg, build_prompt(project, md))
    until = detect_cap(rc, output)
    if until is not None:
        store.write_text(store.state_dir(project) / "cap-until", until.isoformat())
        _alert(
            project,
            "cap",
            f"Usage cap reached. The dev loop resumes after {status.clock(until)}.",
        )
        return "capped"
    if rc != 0:
        _alert(
            project,
            "model-failed" if rc != 124 else "model-timeout",
            "The dev loop tick model call timed out."
            if rc == 124
            else "The dev loop tick model call failed.",
        )
        return "failed"
    line = TICKLINE.findall(_final_text(output))
    if line:
        notes.ticklog(project, line[-1])  # private page; never posted
    return "model"


def _invariants(project, live):
    """Print the invariant findings. Headless mode also alerts on a first sighting."""
    from . import (
        check,  # late: check imports dash.lifecycle, and dash.actions imports tick
    )

    try:
        scan = check.run_invariants(
            project,
            headless=not live,
            alert=lambda reason, text: _alert(project, reason, text),
        )
    except Exception:  # noqa: BLE001 - the tick goes on; no message text is printed
        print("FAIL invariant-error runner")
        return
    for line in scan.lines:
        print(line)


def _pass(project) -> str:
    """One tick pass. Returns the outcome word for the post."""
    cfg = projmod.load_project(project)
    state = store.read_json(_state_file(project))
    runs.collect(project)
    # Scan first: reconciliation recreates a missing questions page, which would hide it.
    _invariants(project, projmod.is_live(cfg))
    try:
        notes.reconcile_hold_questions(project)
    except (notes.NotesError, store.StoreError, OSError, ValueError):
        pass  # a damaged questions page: leave it alone, the invariants report it
    slices.drain_pending_board(project)
    d = store.state_dir(project)
    if (d / "PAUSE").exists():
        status.write_status(project)
        return "paused"
    if projmod.is_live(cfg):
        # A live loop session drives this project; a cron or wake-up tick must not
        # start a model session beside it.
        status.write_status(project)
        return "live"
    if store.cap_active(project):
        status.write_status(project)
        return "capped"
    snap = snapshot.build(project)
    md, digest = snap.md, snap.digest
    last = state.get("last_model_at")
    fresh = (
        last is not None
        and (utc_now() - datetime.datetime.fromisoformat(last)).total_seconds()
        < SKIP_WINDOW_S
    )
    # A finished run nobody applied yet holds its slot, so it always earns a model pass:
    # a worker can end during the model call and be saved in last_hash unseen.
    # An owner decision no pass has seen also earns a model pass, even when the hash
    # already includes it.
    if (
        digest == state.get("last_hash")
        and fresh
        and not snapshot.finished_unapplied(project)
        and not snap.decisions
    ):
        status.write_status(project)
        return "skipped"
    outcome = _run_model(project, cfg, md)
    status.write_status(project)
    if outcome == "model":
        # Acknowledge only what this prompt carried, and write it before the new hash is
        # taken, so a decision made during the call is neither lost nor acknowledged.
        state[snapshot.ACKED] = {**(state.get(snapshot.ACKED) or {}), **snap.decisions}
        store.write_json(_state_file(project), state)
        state.update(
            last_hash=snapshot.build_snapshot(project)[1], last_model_at=store.now_iso()
        )
        store.write_json(_state_file(project), state)
    return outcome


def post_tick_line(project, outcome, started) -> None:
    state = store.read_json(_state_file(project))
    last = state.get("last_model_at")
    summary = status.summarize(project, started) if outcome == "model" else ""
    last_dt = datetime.datetime.fromisoformat(last) if last else None
    notes.notify(
        project,
        status.tick_line(project, outcome, summary, last_model_at=last_dt),
    )


def tick(project) -> int:
    d = store.state_dir(project)
    fd = os.open(d / "tick.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            (d / "tick.requested").touch()
            return 0
        for _ in range(MAX_BACK_TO_BACK):
            (d / "tick.requested").unlink(missing_ok=True)
            started, outcome = store.now_iso(), "failed"
            try:
                outcome = _pass(project)
            finally:
                # A crashed or timed-out pass still posts, as `failed`. A live loop
                # session posts its own updates, so its sync passes stay quiet.
                if outcome != "live":
                    post_tick_line(project, outcome, started)
            if not (d / "tick.requested").exists():
                break
        return 0
    finally:
        os.close(fd)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: devloop-tick PROJECT", file=sys.stderr)
        return 2
    return tick(args[0])
