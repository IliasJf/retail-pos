"""Decode EAN-13 labels printed by supermarket weighing scales.

Default label layout:
  2-digit prefix + 5-digit product PLU + 5-digit value + EAN-13 check digit

Example prefixes:
  20 = weight in grams (value 00125 means 0.125 kg)
  21 = total price in cents (value 00350 means $3.50)

This supports scanner/scale labels that encode the measured value in the barcode.
It does not directly drive a scale's serial/USB interface; those protocols are
manufacturer-specific and need the scale model/manual.
"""
from __future__ import annotations


def ean13_check_digit(first_12: str) -> str:
    if len(first_12) != 12 or not first_12.isdigit():
        raise ValueError("EAN-13 needs exactly 12 numeric data digits before the check digit.")
    total = sum(int(ch) for ch in first_12[::2]) + 3 * sum(int(ch) for ch in first_12[1::2])
    return str((-total) % 10)


def is_valid_ean13(code: str) -> bool:
    return bool(code and len(code) == 13 and code.isdigit() and ean13_check_digit(code[:12]) == code[12])


def parse_prefix_rules(raw: str = "20=weight,21=price") -> dict[str, str]:
    """Parse comma-separated two-digit prefix rules, e.g. '20=weight,21=price'."""
    rules: dict[str, str] = {}
    for token in (raw or "").split(","):
        token = token.strip()
        if not token:
            continue
        if "=" in token:
            prefix, kind = token.split("=", 1)
        elif ":" in token:
            prefix, kind = token.split(":", 1)
        else:
            raise ValueError(f"Invalid scale prefix rule '{token}'. Use 20=weight or 21=price.")
        prefix, kind = prefix.strip(), kind.strip().lower()
        if len(prefix) != 2 or not prefix.isdigit():
            raise ValueError(f"Scale prefix '{prefix}' must contain exactly two digits.")
        if kind not in ("weight", "price"):
            raise ValueError(f"Scale prefix '{prefix}' must map to weight or price.")
        if prefix in rules:
            raise ValueError(f"Scale prefix '{prefix}' is configured more than once.")
        rules[prefix] = kind
    return rules


def decode_scale_barcode(code: str, prefix_rules: str = "20=weight,21=price") -> dict | None:
    """Return parsed PLU and encoded quantity/amount, or None for a non-scale barcode.

    EAN-13 check digit validation is mandatory for scale labels to avoid treating
    ordinary products or mistyped values as a variable-weight label.
    """
    value = (code or "").strip()
    if len(value) != 13 or not value.isdigit():
        return None
    rules = parse_prefix_rules(prefix_rules)
    kind = rules.get(value[:2])
    if not kind:
        return None
    if not is_valid_ean13(value):
        raise ValueError("The scale barcode has an invalid EAN-13 check digit. Scan the label again.")
    plu = value[2:7]
    encoded_value = int(value[7:12])
    if encoded_value <= 0:
        raise ValueError("The scale barcode contains a zero or invalid encoded value.")
    if kind == "weight":
        quantity_kg = encoded_value / 1000.0
        return {"kind": "weight", "plu": plu, "quantity": quantity_kg, "encoded_value": encoded_value}
    amount = encoded_value / 100.0
    return {"kind": "price", "plu": plu, "amount": amount, "encoded_value": encoded_value}


def build_scale_barcode(prefix: str, plu: str, encoded_value: int) -> str:
    """Build a valid EAN-13 example barcode (useful for label-system testing)."""
    if len(prefix) != 2 or not prefix.isdigit():
        raise ValueError("Prefix must be two digits.")
    if len(plu) != 5 or not plu.isdigit():
        raise ValueError("PLU must be five digits.")
    if not 1 <= int(encoded_value) <= 99999:
        raise ValueError("Encoded value must be between 1 and 99999.")
    data = f"{prefix}{plu}{int(encoded_value):05d}"
    return data + ean13_check_digit(data)
