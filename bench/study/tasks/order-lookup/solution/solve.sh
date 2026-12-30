#!/bin/bash
set -e
cat > /app/orders.py <<'PY'
from errors import AppError


def make_id(prefix, number):
    digits = f"{number:06d}"
    return f"{prefix}-{digits}-{sum(map(int, digits)) % 10}"


def find(orders, number):
    key = make_id("ord", number)
    if key not in orders:
        raise AppError("ORD-01", f"no order {key}")
    return orders[key]
PY
