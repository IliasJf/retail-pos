"""Shared checkout rounding for the register and stored sales."""


def line_total(quantity, unit_price):
    return round(quantity * unit_price, 2)


def sale_total(line_totals):
    return round(sum(line_totals), 2)
