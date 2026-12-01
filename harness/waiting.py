"""Usage limits of the Claude subscription: detection, reset time and waiting (change 0008).

How `claude -p` reports a usage limit is not documented. The Claude Code docs give the
interactive wording ("You've hit your session limit · resets 3:45pm", "You've hit your weekly
limit · resets Mon 12:00am"); older versions printed "Claude AI usage limit reached|<unix time>".
`classify_limit` matches those forms in any text the session produced and never matches the
throttling message "... (not your usage limit)". Reset clock times are read in the machine's
local time zone, plus a margin.

Test hooks (read only here): HARNESS_NOW (ISO datetime) fixes "now"; HARNESS_SLEEP=record:<file>
appends each wait in seconds to <file> instead of sleeping.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

BACKOFF_MINUTES = (15, 30, 60)
RESET_MARGIN = dt.timedelta(minutes=2)
DEFAULT_MAX_WAIT_S = 8 * 3600
MIN_WAIT_S = 60  # a reset in the past or within a minute falls back to backoff (no busy loop)

_LIMIT = re.compile(
    r"hit your (?:[\w-]+ )?limit|usage limit reached|\b\d+-hour limit reached", re.IGNORECASE
)
_NOT_LIMIT = re.compile(r"not your usage limit", re.IGNORECASE)
_RESET = re.compile(
    r"resets?\s+(?:at\s+)?(?:(mon|tue|wed|thu|fri|sat|sun)\w*\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
    re.IGNORECASE,
)
_UNIX = re.compile(r"\|(\d{10})\b")
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass
class Limit:
    text: str
    resets_at: dt.datetime | None = None


def now() -> dt.datetime:
    fixed = os.environ.get("HARNESS_NOW")
    if fixed:
        value = dt.datetime.fromisoformat(fixed)
        return value if value.tzinfo else value.astimezone()
    return dt.datetime.now().astimezone()


def parse_duration(value: str | int | float | None, default_s: int) -> int:
    """Seconds from `8h`, `90m`, `30s`, `1h30m` or a plain number of seconds."""
    if value is None or value == "":
        return default_s
    if isinstance(value, int | float):
        return int(value)
    text = str(value).strip().lower()
    if text.isdecimal():
        return int(text)
    parts = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?", text)
    if not parts or not any(parts.groups()):
        raise ValueError(f"not a duration: {value!r} (use for example 8h, 90m or 30s)")
    hours, minutes, seconds = (int(g) if g else 0 for g in parts.groups())
    return hours * 3600 + minutes * 60 + seconds


def reset_time(text: str, after: dt.datetime) -> dt.datetime | None:
    """The next reset named in `text`, in local time, after `after`, plus the margin."""
    unix = _UNIX.search(text)
    if unix:
        return dt.datetime.fromtimestamp(int(unix.group(1))).astimezone() + RESET_MARGIN
    match = _RESET.search(text)
    if not match:
        return None
    day, hour_text, minute_text, meridiem = match.groups()
    hour, minute = int(hour_text), int(minute_text or 0)
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem.lower() == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    local = after.astimezone()
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day:
        ahead = (_DAYS.index(day.lower()[:3]) - candidate.weekday()) % 7
        candidate += dt.timedelta(days=ahead)
        if candidate <= local:
            candidate += dt.timedelta(days=7)
    elif candidate <= local:
        candidate += dt.timedelta(days=1)
    return candidate + RESET_MARGIN


def classify_limit(texts: Sequence[str], at: dt.datetime | None = None) -> Limit | None:
    """A usage limit named in any of `texts` (result, errors, stderr), or None."""
    for text in texts:
        block = str(text or "")
        for line in block.splitlines():
            if _LIMIT.search(line) and not _NOT_LIMIT.search(line):
                # The reset time may be on a neighboring line of the same message.
                reset = reset_time(line, at or now()) or reset_time(block, at or now())
                return Limit(line.strip()[:300], reset)
    return None


@dataclass
class WaitPlan:
    """Decides how long to wait after each usage limit, within a total budget."""

    max_wait_s: int = DEFAULT_MAX_WAIT_S
    waited_s: int = 0
    limits: int = 0
    without_reset: int = 0
    history: list[int] = field(default_factory=list)

    def next_wait(self, limit: Limit, at: dt.datetime) -> tuple[int | None, str]:
        """(seconds to wait, explanation); None means stop now."""
        self.limits += 1
        known = None if limit.resets_at is None else int((limit.resets_at - at).total_seconds())
        if known is not None and known >= MIN_WAIT_S and limit.resets_at is not None:
            self.without_reset = 0
            wait = known
            if self.waited_s + wait > self.max_wait_s:
                return (
                    None,
                    f"the limit resets at {limit.resets_at:%a %H:%M}, beyond the wait budget",
                )
            return wait, f"waiting until {limit.resets_at:%H:%M}"
        minutes = BACKOFF_MINUTES[min(self.without_reset, len(BACKOFF_MINUTES) - 1)]
        self.without_reset += 1
        wait = minutes * 60
        if self.waited_s + wait > self.max_wait_s:
            return None, "the wait budget is used up"
        return wait, f"no usable reset time; backing off {minutes} min"

    def session_ok(self) -> None:
        self.without_reset = 0

    def record(self, seconds: int) -> None:
        self.waited_s += seconds
        self.history.append(seconds)


def sleep(seconds: int, on_tick: Callable[[int], None] | None = None) -> None:
    """Sleep in steps of at most 60 s, calling on_tick(remaining) before each step."""
    hook = os.environ.get("HARNESS_SLEEP", "")
    if hook.startswith("record:"):
        with Path(hook[len("record:") :]).open("a", encoding="utf-8") as handle:
            handle.write(f"{seconds}\n")
        return
    remaining = seconds
    while remaining > 0:
        if on_tick:
            on_tick(remaining)
        step = min(60, remaining)
        time.sleep(step)
        remaining -= step


def format_duration(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes = rest // 60
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"
