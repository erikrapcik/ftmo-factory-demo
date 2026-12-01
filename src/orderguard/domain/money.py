"""Decimal helpers."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_CENT = Decimal("0.01")


def display_amount(amount: Decimal) -> str:
    """Two decimals, half up, no thousands separator (for example `1500.00`)."""
    return format(amount.quantize(_CENT, rounding=ROUND_HALF_UP), "f")
