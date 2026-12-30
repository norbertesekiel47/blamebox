#!/bin/bash
set -e
cat > /app/receipt.py <<'PY'
def money(cents):
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d} EUR"


def receipt(day, items):
    lines = [f"Date: {day:%d.%m.%Y}"]
    lines += [f"{name}: {money(cents)}" for name, cents in items]
    return [*lines, f"Total: {money(sum(cents for _, cents in items))}"]
PY
