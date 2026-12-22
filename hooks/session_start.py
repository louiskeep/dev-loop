"""SessionStart hook: tell the session the loop's merge rules exist.

The text is short on purpose. The procedure lives in the dev-loop skill, which
loads only when loop work starts.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

_PREAMBLE = (
    Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    / "skills"
    / "dev-loop"
    / "PREAMBLE.md"
)


def main() -> int:
    try:
        text = _PREAMBLE.read_text().strip()
    except OSError:
        return 0
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": text,
                }
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
