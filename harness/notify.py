"""Desktop notifications for the owner (change 0008): macOS only, never fatal.

Off with HARNESS_NOTIFY=0 or `[tool.harness.loop] notify = false`. HARNESS_OSASCRIPT overrides
the osascript binary (tests). Runs from the loop process, never from an agent session.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys


def enabled(config_value: object = True) -> bool:
    env = os.environ.get("HARNESS_NOTIFY")
    if env is not None and env.strip() != "":
        return env.strip().lower() not in ("0", "false", "no", "off")
    if isinstance(config_value, str):
        return config_value.strip().lower() not in ("0", "false", "no", "off")
    return config_value is not False


def notify(title: str, message: str, config_value: object = True) -> bool:
    """Show a notification; True when osascript ran successfully."""
    if not enabled(config_value):
        return False
    binary = os.environ.get("HARNESS_OSASCRIPT") or (
        shutil.which("osascript") if sys.platform == "darwin" else None
    )
    if not binary:
        return False

    # json.dumps gives a double-quoted string with escapes that AppleScript accepts.
    def quote(text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    script = f"display notification {quote(message[:200])} with title {quote(title[:80])}"
    try:
        proc = subprocess.run(
            [binary, "-e", script], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0
