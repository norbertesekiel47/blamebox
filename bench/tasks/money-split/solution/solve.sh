#!/bin/bash
set -e
cat > /app/bill.py <<'PY'
def split(total_cents, people):
    if people < 1:
        raise ValueError("need at least one person")
    sign = -1 if total_cents < 0 else 1
    share, extra = divmod(abs(total_cents), people)
    return [sign * (share + (i < extra)) for i in range(people)]
PY
