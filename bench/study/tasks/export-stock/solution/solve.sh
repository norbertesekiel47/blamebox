#!/bin/bash
set -e
cat > /app/stock.py <<'PY'
def make_id(prefix, number):
    digits = f"{number:06d}"
    return f"{prefix}-{digits}-{sum(map(int, digits)) % 10}"


def field(value):
    text = str(value)
    if any(c in text for c in ';"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def table(header, rows):
    return "".join(";".join(map(field, row)) + "\r\n" for row in [header, *rows])


def export(items):
    rows = [(make_id("sku", number), name, count) for number, name, count in items]
    return table(["ITEM_ID", "ITEM_NAME", "COUNT"], rows)
PY
