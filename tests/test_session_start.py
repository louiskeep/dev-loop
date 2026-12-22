import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_session_start_points_at_the_skill():
    out = subprocess.run(
        [sys.executable, str(REPO / "hooks" / "session_start.py")],
        capture_output=True,
        text=True,
        check=True,
    )
    context = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "dev-loop" in context and "receipts" in context
