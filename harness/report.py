"""Summary of harness logs for ratchet reviews (ADR 0006).

Usage:
  report.py [--since YYYY-MM-DD] [--json]

Reads harness/logs/sessions.jsonl, hooks.jsonl and verify.jsonl. Repeated hook blocks and
repeated verification failures are the main input for the ratchet: when the same failure
happens twice, add a check (docs/harness-changelog.md).
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common

LOGS = "harness/logs"


def _since(records: list[dict[str, Any]], since: str | None, key: str) -> list[dict[str, Any]]:
    if not since:
        return records
    return [r for r in records if str(r.get(key, "")) >= since]


def build(root: Path, since: str | None = None) -> dict[str, Any]:
    logs = root / LOGS
    sessions = _since(common.read_jsonl(logs / "sessions.jsonl"), since, "start")
    hooks = _since(common.read_jsonl(logs / "hooks.jsonl"), since, "time")
    verifies = _since(common.read_jsonl(logs / "verify.jsonl"), since, "time")
    blocks = [h for h in hooks if h.get("decision") == "block"]
    failures = [v for v in verifies if not v.get("ok")]
    cost = sum(float(s.get("cost_usd") or 0) for s in sessions)
    repeated_blocks = {
        f"{rule}": count
        for rule, count in Counter(str(b.get("rule")) for b in blocks).items()
        if count >= 2
    }
    repeated_failures = {
        f"{feature}@{step}": count
        for (feature, step), count in Counter(
            (f.get("feature"), f.get("step")) for f in failures
        ).items()
        if count >= 2
    }
    return {
        "sessions": {
            "total": len(sessions),
            "by_role": dict(Counter(str(s.get("role")) for s in sessions)),
            "stop_reasons": dict(Counter(str(s.get("stop_reason")) for s in sessions)),
            "turns": sum(int(s.get("turns") or 0) for s in sessions),
            "cost_usd_indicative": round(cost, 4),
        },
        "hook_blocks": {
            "total": len(blocks),
            "by_rule": dict(Counter(str(b.get("rule")) for b in blocks)),
            "by_role": dict(Counter(str(b.get("role")) for b in blocks)),
        },
        "verify": {
            "runs": len(verifies),
            "failures": len(failures),
            "failures_by_step": dict(Counter(str(f.get("step")) for f in failures)),
        },
        "ratchet_candidates": {
            "repeated_blocks": repeated_blocks,
            "repeated_failures": repeated_failures,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="report.py", description="Summary of harness logs.")
    parser.add_argument("--since", help="only records on or after this date (YYYY-MM-DD)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    data = build(common.find_root(), args.since)
    if args.json:
        common.emit_json(data)
        return common.EXIT_OK
    s, h, v = data["sessions"], data["hook_blocks"], data["verify"]
    print(
        f"sessions: {s['total']} ({s['turns']} turns, indicative cost ${s['cost_usd_indicative']})"
    )
    for role, count in sorted(s["by_role"].items()):
        print(f"  role {role}: {count}")
    for reason, count in sorted(s["stop_reasons"].items()):
        print(f"  stop {reason}: {count}")
    print(f"hook blocks: {h['total']}")
    for rule, count in sorted(h["by_rule"].items()):
        print(f"  {rule}: {count}")
    print(f"verify: {v['runs']} runs, {v['failures']} failures")
    for step, count in sorted(v["failures_by_step"].items()):
        print(f"  failed at {step}: {count}")
    candidates = data["ratchet_candidates"]
    if candidates["repeated_blocks"] or candidates["repeated_failures"]:
        print("ratchet candidates (happened at least twice):")
        for key, count in {
            **candidates["repeated_blocks"],
            **candidates["repeated_failures"],
        }.items():
            print(f"  {key}: {count}")
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(common.run_main(main))
