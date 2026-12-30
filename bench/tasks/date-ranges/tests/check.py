"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from stays import nights, overlap
assert nights("2026-02-27", "2026-03-02") == 3
assert overlap(("2026-01-01", "2026-01-05"), ("2026-01-03", "2026-01-09")) == 2
assert overlap(("2026-01-01", "2026-01-05"), ("2026-01-05", "2026-01-09")) == 0
assert overlap(("2026-01-01", "2026-01-02"), ("2026-03-05", "2026-03-09")) == 0
assert overlap(("2026-01-01", "2026-01-31"), ("2026-01-10", "2026-01-12")) == 2
