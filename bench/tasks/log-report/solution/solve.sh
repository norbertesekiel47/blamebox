#!/bin/bash
set -e
python3 - <<'PY'
from collections import Counter

hours = Counter()
with open("/app/server.log") as f:
    for line in f:
        if line.startswith(" "):
            continue
        stamp, level = line.split()[:2]
        if level == "ERROR":
            hours[f"{stamp[:10]} {stamp[11:13]}:00"] += 1
with open("/app/report.txt", "w") as f:
    for hour in sorted(hours):
        f.write(f"{hour} {hours[hour]}\n")
PY
