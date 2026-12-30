#!/bin/bash
set -e
cat > /app/export.py <<'PY'
def money(cents):
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d} EUR"


def field(value):
    text = str(value)
    if any(c in text for c in ';"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def table(header, rows):
    return "".join(";".join(map(field, row)) + "\r\n" for row in [header, *rows])


def export(orders):
    rows = [(o["id"], f"{o['day']:%d.%m.%Y}", o["customer"], money(o["total"])) for o in orders]
    return table(["ORDER_ID", "ORDER_DATE", "CUSTOMER", "TOTAL_AMOUNT"], rows)
PY
