#!/bin/bash
set -e
cat > /app/stays.py <<'PY'
from datetime import date


def nights(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def overlap(a, b):
    return max(0, nights(max(a[0], b[0]), min(a[1], b[1])))
PY
