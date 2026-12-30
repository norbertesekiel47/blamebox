#!/bin/bash
set -e
cat > /app/due.py <<'PY'
from datetime import timedelta

from errors import AppError


def due(issued, days):
    if days < 0:
        raise AppError("INV-02", f"negative number of days {days}")
    day = issued + timedelta(days=days)
    if day.weekday() >= 5:
        day += timedelta(days=7 - day.weekday())
    return f"{day:%d.%m.%Y}"
PY
