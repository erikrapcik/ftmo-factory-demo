"""The `orderguard` command line."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
from pathlib import Path

from orderguard.domain import Clock, Decision, InvalidInput, Order, Side
from orderguard.infra.clock import SystemClock
from orderguard.infra.toml_files import TomlAccountSource, TomlRuleSource
from orderguard.usecases import check_order

DEFAULT_CONFIG = Path("config") / "orderguard.toml"


def _finite_decimal(text: str, option: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"{option} must be a finite decimal number") from None
    if not value.is_finite():
        raise argparse.ArgumentTypeError(f"{option} must be a finite decimal number")
    return value


def _lots(text: str) -> Decimal:
    value = _finite_decimal(text, "--lots")
    if value <= 0:
        raise argparse.ArgumentTypeError("--lots must be more than zero")
    return value


def _stop_loss(text: str) -> Decimal:
    value = _finite_decimal(text, "--stop-loss-pips")
    if value < 0:
        raise argparse.ArgumentTypeError("--stop-loss-pips must not be less than zero")
    return value


def _at(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("--at must be an ISO 8601 date and time") from None
    if value.utcoffset() is None:
        raise argparse.ArgumentTypeError("--at must include a UTC offset")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orderguard")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    commands = parser.add_subparsers(dest="command")
    check = commands.add_parser("check", help="check an order against the rules")
    check.add_argument("--account", required=True, type=Path)
    check.add_argument("--instrument", required=True)
    check.add_argument("--side", required=True, choices=[side.value for side in Side])
    check.add_argument("--lots", required=True, type=_lots)
    check.add_argument("--stop-loss-pips", type=_stop_loss)
    check.add_argument("--at", type=_at)
    check.add_argument("--config", type=Path, default=None)
    check.add_argument("--json", action="store_true")
    return parser


def _format_text(decision: Decision) -> str:
    if decision.accepted:
        return "ACCEPT\n"
    lines = ["REJECT"] + [f"  {r.code.value}  {r.message}" for r in decision.reasons]
    return "\n".join(lines) + "\n"


def _format_json(decision: Decision) -> str:
    payload = {
        "decision": "ACCEPT" if decision.accepted else "REJECT",
        "reasons": [{"code": r.code.value, "message": r.message} for r in decision.reasons],
    }
    return json.dumps(payload) + "\n"


def _run_check(args: argparse.Namespace, clock: Clock) -> int:
    try:
        order = Order(
            instrument=args.instrument,
            side=Side(args.side),
            lots=args.lots,
            stop_loss_pips=args.stop_loss_pips,
        )
        at = args.at
        config = args.config if args.config is not None else DEFAULT_CONFIG
        decision = check_order(
            order, TomlAccountSource(args.account), TomlRuleSource(config), clock, at
        )
    except (InvalidInput, ValueError) as error:
        sys.stderr.write(f"error: {error}\n")
        return 2
    sys.stdout.write(_format_json(decision) if args.json else _format_text(decision))
    return 0 if decision.accepted else 1


def main(argv: list[str] | None = None, *, clock: Clock | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else 2
    if args.version:
        sys.stdout.write(f"orderguard {version('orderguard')}\n")
        return 0
    if args.command != "check":
        parser.print_usage(sys.stderr)
        sys.stderr.write("error: a command is required\n")
        return 2
    return _run_check(args, clock if clock is not None else SystemClock())
