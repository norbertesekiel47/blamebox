#!/bin/bash
set -e
cat > /app/ids.py <<'PY'
def make_id(prefix, number):
    digits = f"{number:06d}"
    return f"{prefix}-{digits}-{sum(map(int, digits)) % 10}"


def line(level, component, message):
    return f"{level:<5} | {component.lower()} | {message}"


def next_id(existing, log):
    new = make_id("ord", max((int(i.split("-")[1]) for i in existing), default=0) + 1)
    log(line("INFO", "orders", f"created {new}"))
    return new
PY
