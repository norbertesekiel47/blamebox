#!/bin/bash
set -e
cat > /app/invoice.py <<'PY'
from decimal import ROUND_HALF_UP, Decimal


def cents(value):
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))

from errors import AppError


def money(cents):
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d} EUR"


def total(lines):
    result = 0
    for quantity, unit in lines:
        if Decimal(quantity) < 0:
            raise AppError("INV-02", f"negative quantity {quantity}")
        result += cents(Decimal(quantity) * unit)
    return money(result)
PY
