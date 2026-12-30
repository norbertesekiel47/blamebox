#!/bin/bash
set -e
cat > /app/audit.py <<'PY'
def line(level, component, message):
    return f"{level:<5} | {component.lower()} | {message}"


def entry(day, user, action):
    return line("WARN", "audit", f"{day:%d.%m.%Y} {user} {action}")
PY
