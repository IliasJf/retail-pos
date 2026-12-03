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


def tax_included(gross, rate):
    """Tax contained in a tax-inclusive amount: 12.00 at 20% contains 2.00."""
    rate = to_decimal(rate)
    if rate <= 0:
        return 0.0
    return round_money(to_decimal(gross) * rate / (100 + rate))


def sale_total(line_totals):
    return round_money(sum((to_decimal(value) for value in line_totals), Decimal(0)))


def tax_summary(lines):
    """Group sale lines by tax rate: [{rate, net, tax, gross}] sorted by rate, skipping 0% lines."""
    groups = {}
    for line in lines:
        rate = float(line["tax_rate"] or 0)
        if rate <= 0:
            continue
        group = groups.setdefault(rate, {"gross": [], "tax": []})
        group["gross"].append(line["line_total"])
        group["tax"].append(line["tax_amount"])
    result = []
    for rate in sorted(groups):
        gross, tax = sale_total(groups[rate]["gross"]), sale_total(groups[rate]["tax"])
        result.append({"rate": rate, "net": round_money(to_decimal(gross) - to_decimal(tax)), "tax": tax, "gross": gross})
    return result
