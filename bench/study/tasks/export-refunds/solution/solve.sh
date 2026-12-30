#!/bin/bash
set -e
cat > /app/refunds.py <<'PY'
def money(cents):
    whole = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{whole},{abs(cents) % 100:02d} EUR"


def line(level, component, message):
    return f"{level:<5} | {component.lower()} | {message}"


def field(value):
    text = str(value)
    if any(c in text for c in ';"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def table(header, rows):
    return "".join(";".join(map(field, row)) + "\r\n" for row in [header, *rows])


def export(refunds, log):
    text = table(["REFERENCE", "REFUND_REASON", "AMOUNT"], [(r, why, money(c)) for r, why, c in refunds])
    log(line("INFO", "refunds", f"exported {len(refunds)} refunds"))
    return text
PY
