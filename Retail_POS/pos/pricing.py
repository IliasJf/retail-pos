"""Shared checkout rounding for the register and stored sales.

Amounts are still stored as 2-decimal REAL values, but every calculation that can
produce fractions of a cent is done in Decimal and rounded half-up, so results
match what a customer would calculate on paper (0.025 -> 0.03, not 0.02).
"""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def to_decimal(value):
    """Exact decimal for a stored float (uses its shortest repr, e.g. 0.1 -> '0.1')."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def round_money(value):
    return float(to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP))


def line_total(quantity, unit_price):
    return round_money(to_decimal(quantity) * to_decimal(unit_price))


def sale_total(line_totals):
    return round_money(sum((to_decimal(value) for value in line_totals), Decimal(0)))
