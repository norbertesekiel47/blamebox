#!/bin/bash
set -e
cat > /app/payments.py <<'PY'
from decimal import ROUND_HALF_UP, Decimal


def cents(value):
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))

from errors import AppError


def money(cents):
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d} EUR"


def line(level, component, message):
    return f"{level:<5} | {component.lower()} | {message}"


def read(rows, log):
    result = {}
    for reference, euros in rows:
        if reference in result:
            raise AppError("PAY-03", f"{reference} appears twice")
        result[reference] = cents(Decimal(euros) * 100)
    log(line("INFO", "payments", f"total {money(sum(result.values()))}"))
    return result
PY
