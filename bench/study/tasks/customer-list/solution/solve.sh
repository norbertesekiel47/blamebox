#!/bin/bash
set -e
cat > /app/customers.py <<'PY'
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


def export(customers):
    rows = [(make_id("cus", n), name, f"{since:%d.%m.%Y}") for n, name, since in sorted(customers)]
    return table(["CUSTOMER_ID", "CUSTOMER_NAME", "CUSTOMER_SINCE"], rows)
PY
