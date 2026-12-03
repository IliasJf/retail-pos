from datetime import date
from math import isfinite

from .pricing import line_total


def validate_offer(offer):
    rule = dict(offer)
    rule["name"] = rule["name"].strip()
    rule["coupon"] = rule["coupon"].strip().upper()
    start = date.fromisoformat(rule["starts_on"])
    end = date.fromisoformat(rule["ends_on"])
    if not rule["name"] or start > end:
        raise ValueError("Enter an offer name and a valid date range.")
    rule["starts_on"], rule["ends_on"] = start.isoformat(), end.isoformat()
    value, size = rule["value"], rule["bundle_qty"]
    if not isfinite(value) or value <= 0:
        raise ValueError("Enter a positive discount or bundle price.")
    if rule["kind"] == "percent":
        if value > 100:
            raise ValueError("A percentage discount cannot exceed 100%.")
        rule["bundle_qty"] = 1
    elif rule["kind"] == "bundle":
        if size < 2 or value != round(value, 2):
            raise ValueError("A bundle needs at least two units and a price in cents.")
    else:
        raise ValueError("Unknown promotion type.")
    return rule


def best_offer(quantity, price, offers):
    best = line_total(quantity, price)
    label = ""
    for offer in offers:
        if offer["kind"] == "percent":
            candidate = line_total(quantity, price * (1 - offer["value"] / 100))
        else:
            bundles, remainder = divmod(quantity, offer["bundle_qty"])
            candidate = round(bundles * offer["value"] + remainder * price, 2)
        if candidate < best:
            best, label = candidate, offer["name"]
    return best, label
